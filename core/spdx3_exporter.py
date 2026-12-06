# core/spdx3_exporter.py
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 SBOMcraft Project

import json
import re
from collections import Counter
from datetime import datetime, timezone
import uuid

# SPDX 3.0.1 の SbomType 公式語彙定義
VALID_SBOM_TYPES = {"analyzed", "build", "deployed", "design", "runtime", "source"}

# SPDX 3.0.1 の HashAlgorithm 公式語彙（JSON Schema の enum）
VALID_HASH_ALGORITHMS = {
    "adler32", "blake2b256", "blake2b384", "blake2b512", "blake3",
    "crystalsDilithium", "crystalsKyber", "falcon",
    "md2", "md4", "md5", "md6", "other",
    "sha1", "sha224", "sha256", "sha384",
    "sha3_224", "sha3_256", "sha3_384", "sha3_512", "sha512",
}

# SPDX 2.3 の表記（大文字・ハイフン等）→ 3.0.1 語彙。比較は大文字化して "-" "_" を除いたキーで行う
_HASH_ALGORITHM_MAP = {
    "SHA1": "sha1", "SHA224": "sha224", "SHA256": "sha256",
    "SHA384": "sha384", "SHA512": "sha512",
    "SHA3224": "sha3_224", "SHA3256": "sha3_256",
    "SHA3384": "sha3_384", "SHA3512": "sha3_512",
    "BLAKE2B256": "blake2b256", "BLAKE2B384": "blake2b384", "BLAKE2B512": "blake2b512",
    "BLAKE3": "blake3",
    "MD2": "md2", "MD4": "md4", "MD5": "md5", "MD6": "md6",
    "ADLER32": "adler32",
}

# SPDX 3.0.1 の RelationshipType 公式語彙（JSON Schema の enum）
VALID_RELATIONSHIP_TYPES = {
    "affects", "amendedBy", "ancestorOf", "availableFrom", "configures", "contains",
    "coordinatedBy", "copiedTo", "delegatedTo", "dependsOn", "descendantOf", "describes",
    "doesNotAffect", "expandsTo", "exploitCreatedBy", "fixedBy", "fixedIn", "foundBy",
    "generates", "hasAddedFile", "hasAssessmentFor", "hasAssociatedVulnerability",
    "hasConcludedLicense", "hasDataFile", "hasDeclaredLicense", "hasDeletedFile",
    "hasDependencyManifest", "hasDistributionArtifact", "hasDocumentation", "hasDynamicLink",
    "hasEvidence", "hasExample", "hasHost", "hasInput", "hasMetadata", "hasOptionalComponent",
    "hasOptionalDependency", "hasOutput", "hasPrerequisite", "hasProvidedDependency",
    "hasRequirement", "hasSpecification", "hasStaticLink", "hasTest", "hasTestCase",
    "hasVariant", "invokedBy", "modifiedBy", "other", "packagedBy", "patchedBy",
    "publishedBy", "reportedBy", "republishedBy", "serializedInArtifact", "testedOn",
    "trainedOn", "underInvestigationFor", "usesTool",
}


# ライセンスの「主張なし」「なし」を表す SPDX 3.0.1 の予約個体（ExpandedLicensing の IndividualLicensingInfo）
# 仕様ページ: model/ExpandedLicensing/Individuals/NoAssertionLicense（NoneLicense は同じ形と想定）
# ※ SHACL で検証済
NO_ASSERTION_LICENSE_IRI = "https://spdx.org/rdf/3.0.1/terms/ExpandedLicensing/NoAssertionLicense"
NONE_LICENSE_IRI = "https://spdx.org/rdf/3.0.1/terms/ExpandedLicensing/NoneLicense"

_LICENSE_LIST_PREFIXES = ("https://spdx.org/licenses/", "http://spdx.org/licenses/")


def parse_created_strict(value):
    """日時文字列を、3.0.1 の DateTime 形式（UTC・秒精度の YYYY-MM-DDThh:mm:ssZ）に変換する。
    解析できない場合、または空の場合は None を返す（ダイアログの入力検証用）。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_created(value):
    """created を 3.0.1 の DateTime 形式に正規化する。解析できない場合は現在時刻（UTC）を返す。"""
    return parse_created_strict(value) or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sbom_type_from_comment(comment):
    """SPDX 2.3 のコメント内の「Generation Context: Deployed」から、
    3.0.1 の sbomType（analyzed / build / deployed / design / runtime / source）を取り出す。
    語彙に一致しない場合は None（推測はしない）。
    変換ダイアログの既定値に使える。"""
    if not isinstance(comment, str):
        return None
    m = re.search(r"generation\s*context\s*:\s*([A-Za-z]+)", comment, re.IGNORECASE)
    if not m:
        return None
    value = m.group(1).lower()
    return value if value in VALID_SBOM_TYPES else None


# 3.0.1 に出力する 2.3 の Package プロパティ（これ以外は変換レポートの「出力しなかった情報」に数える）
_EXPORTED_PACKAGE_KEYS = {
    "SPDXID", "name", "versionInfo", "version", "supplier", "originator",
    "downloadLocation", "homepage", "summary", "comment", "copyrightText", "copyright",
    "licenseDeclared", "declared_license", "licenseConcluded", "concluded_license",
    "checksums", "externalRefs", "packageUrl", "purl",
}
_HANDLED_NODE_TYPES = {"package", "relationship", "licenses"}
# 出力対象ではないが、情報を持たない構造用のノード（変換レポートの「出力しなかったノード」に数えない）
# SBOMcraft のツリー構造用ノード。document はルート、document_info は文書ヘッダ（名前・作成情報などは
# 変換ダイアログの meta_data 経由で出力する）。*_folder は collect_nodes() 側で除外している。
# file / snippet などは情報を持つので、ここには入れない（出力しなければ「出力しなかったノード」に数える）
_STRUCTURAL_NODE_TYPES = {"root", "document", "document_info"}


def _is_empty_value(v):
    return v is None or v == "" or v == [] or v == {}


def _meaningful_uri(value):
    """URI 型のプロパティ用。空、NOASSERTION、NONE は「値なし」として None を返す。
    3.0.1 の software_downloadLocation / software_homePage は xsd:anyURI で、
    NOASSERTION / NONE を表す仕組みがないため、プロパティ自体を出力しない。"""
    if not isinstance(value, str):
        return None
    v = value.strip()
    if not v or v.upper() in ("NOASSERTION", "NONE"):
        return None
    return v


def _meaningful_text(value):
    """文字列型のプロパティ用。空（空白のみを含む）は None を返す。"""
    if not isinstance(value, str):
        return None
    return value if value.strip() else None


def to_spdx3_hash_algorithm(algo):
    """SPDX 2.3 のチェックサムアルゴリズム名を 3.0.1 の HashAlgorithm 語彙に変換する。
    語彙にないものは "other" を返す。"""
    if not algo:
        return "other"      # アルゴリズムが不明なものを sha256 と偽らない
    if algo in VALID_HASH_ALGORITHMS:
        return algo
    key = algo.upper().replace("-", "").replace("_", "")
    return _HASH_ALGORITHM_MAP.get(key, "other")


def to_spdx3_relationship_type(raw):
    """SPDX 2.3 の関係タイプ（DEPENDS_ON 等）を 3.0.1 の camelCase 語彙に変換する。
    変換後も語彙にないものは "other" を返す。"""
    if not raw:
        return "dependsOn"
    if raw in VALID_RELATIONSHIP_TYPES:
        return raw
    parts = raw.lower().split("_")
    converted = parts[0] + "".join(p.capitalize() for p in parts[1:])
    if converted in VALID_RELATIONSHIP_TYPES:
        return converted
    return "other"

def convert_node_to_spdx3(root_node, output_path: str, meta_data: dict = None):
    """
    SBOMcraftの内部ツリーデータを走査し、
    SPDX 3.0.1 の正式仕様（Core / Software / ExpandedLicensing プロファイル）に準拠した 
    JSON-LD データを構築する。
    パッケージ間の依存関係、ライセンス関係、および抽出ライセンス情報を独立したノードとして生成する。
    """
    if meta_data is None:
        meta_data = {}

    # 1. メタデータの取得
    doc_name = meta_data.get("document_name", "SBOM-Document")
    creator_str = meta_data.get("creator", "Organization: Unknown") 
    tool_str = meta_data.get("tool_name", "Tool: SBOMcraft-v1.0") 
    created_raw = meta_data.get("created")
    created = normalize_created(created_raw)
    report = {
        "packages": 0, "relationships": 0, "license_relationships": 0,
        "custom_licenses": 0, "license_expressions": 0, "agents": 0,
        "unexported_properties": Counter(),
        "unexported_external_refs": Counter(),
        "unexported_nodes": Counter(),
        "warnings": [],
    }
    if created_raw and parse_created_strict(created_raw) is None:
        report["warnings"].append(f"created を解析できないため、現在時刻に置き換えた: {created_raw!r}")
    user_comment = meta_data.get("comment", "") 
    # sbomType が正。指定が無いときだけ、2.3 のコメントの Generation Context から補う
    sbom_type_val = (meta_data.get("sbom_type")
                     or sbom_type_from_comment(user_comment)
                     or "analyzed")
    sbom_type_val = str(sbom_type_val).strip().lower()
    data_license_raw = meta_data.get("data_license", "CC0-1.0")

    # ライセンス表記を SPDX の公式URI形式に正規化
    if not data_license_raw.startswith("http"):
        data_license = f"https://spdx.org/licenses/{data_license_raw}"
    else:
        data_license = data_license_raw

    # 要素 ID の基準となる名前空間。
    #  - 元の 2.3 の documentNamespace がある場合は、それに "-specv3" を付ける（公式ツールと同じ規則）
    #  - 無い場合は、ドキュメント名（IRI に使えない文字は置換）と乱数から作る
    # 文書（SpdxDocument）の ID は「<基準>/document0」とする
    document_namespace = (meta_data.get("document_namespace") or "").strip()
    if document_namespace.startswith(("http://", "https://")):
        base_ns = document_namespace.rstrip("#/") + "-specv3"
    else:
        doc_uuid = str(uuid.uuid4())[:8]
        safe_doc_name = re.sub(r"[^A-Za-z0-9._-]+", "-", doc_name).strip("-") or "sbom"
        base_ns = f"http://spdx.org/spdxdocs/{safe_doc_name}-{doc_uuid}-specv3"

    graph_nodes = []

    # 2. CreationInfo の構築 (Blank Node ID を使用)
    creation_info_id = "_:creationinfo"

    # 3. エージェント（組織・人物・ツール）の分解とノード生成
    actors_map = {}      # (型, 名前) -> 要素の ID
    used_actor_ids = set()

    def parse_and_create_actor(actor_input, default_type="Organization"):
        if not actor_input or not isinstance(actor_input, str):
            return None

        if ":" in actor_input:
            p_type, name = actor_input.split(":", 1)
            p_type = p_type.strip()
            name = name.strip()
        else:
            p_type = default_type
            name = actor_input.strip()

        # 「情報なし」を表す値は、組織や人物の要素にしない
        if not name or name.upper() in ("NOASSERTION", "NONE"):
            return None

        node_type = "Organization"
        if p_type.lower() in ["person", "p"]:
            node_type = "Person"
        elif p_type.lower() in ["tool", "t"]:
            node_type = "Tool"

        key = (node_type, name)
        if key in actors_map:
            return actors_map[key]

        # IRI に使えない文字を置換し、型を含めて ID を作る。衝突したら連番を付ける
        safe_name = re.sub(r"[^A-Za-z0-9.\-]+", "-", name).strip("-") or "agent"
        base_id = f"{base_ns}#SPDXRef-Actor-{node_type}-{safe_name}"
        actor_id = base_id
        n = 2
        while actor_id in used_actor_ids:
            actor_id = f"{base_id}-{n}"
            n += 1
        used_actor_ids.add(actor_id)
        actors_map[key] = actor_id

        graph_nodes.append({
            "creationInfo": creation_info_id,
            "type": node_type,
            "spdxId": actor_id,
            "name": name
        })
        return actor_id

    creator_id = parse_and_create_actor(creator_str, "Organization")
    tool_id = parse_and_create_actor(tool_str, "Tool")

    created_by_ids = [creator_id] if creator_id else []
    if not created_by_ids:
        # 3.0.1 では createdBy が 1 件以上必須（JSON Schema・SHACL とも違反になる）。無効なファイルを黙って書かない
        raise ValueError(
            "作成者（createdBy）が空です。SPDX 3.0.1 では 1 件以上が必須です"
            "（NOASSERTION / NONE は作成者に使えません）")
    created_using_ids = [tool_id] if tool_id else []

    # CreationInfo ノード自体の定義
    creation_info_node = {
        "type": "CreationInfo",
        "@id": creation_info_id,
        "specVersion": "3.0.1",
        "created": created,
        "createdBy": created_by_ids,
        "createdUsing": created_using_ids
    }
    graph_nodes.append(creation_info_node)

    # 4. ツリーからパッケージノード、リレーションシップノード、および抽出ライセンスノードを収集
    packages_to_process = []
    relationships_to_process = []
    licenses_to_process = []  # ★ 追加: hasExtractedLicensingInfos の収集用

    def collect_nodes(node):
        if not node:
            return
        node_type = getattr(node, "node_type", "")
        if (node_type and node_type not in _HANDLED_NODE_TYPES
                and node_type not in _STRUCTURAL_NODE_TYPES
                and not str(node_type).endswith("_folder")):
            report["unexported_nodes"][node_type] += 1
        if node_type == "package":
            packages_to_process.append(node)
        elif node_type == "relationship":
            relationships_to_process.append(node)
        elif node_type == "licenses":  # ★ 追加: パーサーで抽出されたライセンスノード
            licenses_to_process.append(node)
        
        for child in getattr(node, "children", []):
            collect_nodes(child)

    if root_node:
        collect_nodes(root_node)

    package_ids = []
    license_relationship_ids = []
    root_package_id = None

    # --- ライセンスの参照先を決める ---
    # SHACL は、Relationship の to が「文書内の Element」であることを求める。
    # ライセンスリストの IRI を直接指すと違反になるため、ライセンス式ごとに
    # simplelicensing_LicenseExpression 要素を作り、to はその要素を指す。
    custom_license_id_set = set()
    for _i, _ln in enumerate(licenses_to_process):
        _p = getattr(_ln, "properties", {})
        _lid = _p.get("licenseId", "") or getattr(_ln, "spdx_id", "") or f"LicenseRef-Custom-{_i}"
        custom_license_id_set.add(_lid if _lid.startswith("http") else f"{base_ns}#{_lid}")

    license_expression_ids = {}  # ライセンス式 -> 要素の ID（同じ式は 1 つの要素を共有）

    def license_target(lic):
        lic = (lic or "").strip()
        if not lic or lic.upper() == "NOASSERTION":
            return NO_ASSERTION_LICENSE_IRI
        if lic.upper() == "NONE":
            return NONE_LICENSE_IRI

        # ライセンスリストの IRI で渡された場合は、接頭辞を外して式として扱う
        for prefix in _LICENSE_LIST_PREFIXES:
            if lic.startswith(prefix):
                lic = lic[len(prefix):]
                break
        else:
            if lic.startswith("http"):
                return lic  # それ以外の IRI は、そのまま参照する

        # 文書内に CustomLicense 要素がある LicenseRef- は、その要素を直接指す
        custom_id = f"{base_ns}#{lic}"
        if lic.startswith("LicenseRef-") and custom_id in custom_license_id_set:
            return custom_id

        if lic not in license_expression_ids:
            expr_id = f"{base_ns}#SPDXRef-LicenseExpression-{len(license_expression_ids)}"
            license_expression_ids[lic] = expr_id
            graph_nodes.append({
                "creationInfo": creation_info_id,
                "type": "simplelicensing_LicenseExpression",
                "spdxId": expr_id,
                "simplelicensing_licenseExpression": lic
            })
        return license_expression_ids[lic]

    for idx, pkg in enumerate(packages_to_process):
        properties = getattr(pkg, "properties", {})
        
        pkg_id = properties.get("SPDXID", "") or getattr(pkg, "spdx_id", "") or f"{base_ns}#SPDXRef-Package-{idx}"
        if not pkg_id.startswith("http"):
            pkg_id = f"{base_ns}#{pkg_id}"
            
        package_ids.append(pkg_id)
        if root_package_id is None:
            root_package_id = pkg_id  # 最初のパッケージをルートとみなす
        
        # 出力しない 2.3 のプロパティを数える（filesAnalyzed のように 3.0.1 に対応先が無いものを含む）
        report["packages"] += 1
        for _k, _v in properties.items():
            if _k not in _EXPORTED_PACKAGE_KEYS and not _is_empty_value(_v):
                report["unexported_properties"][_k] += 1

        # name / version は、無いものを補わない（欠落を CISA / NTIA の検証で検出できるようにする）
        pkg_name = properties.get("name", "") or getattr(pkg, "name", "")
        pkg_version = properties.get("versionInfo", "") or properties.get("version", "")

        software_pkg = {
            "creationInfo": creation_info_id,
            "type": "software_Package",
            "spdxId": pkg_id
        }
        if _meaningful_text(pkg_name):
            software_pkg["name"] = pkg_name
        if _meaningful_text(pkg_version):
            software_pkg["software_packageVersion"] = pkg_version
        
        # --- ライセンス処理 (SPDX 3.0 準拠: 独立した Relationship ノードとして生成) ---
        declared_license = properties.get("licenseDeclared") or properties.get("declared_license")
        concluded_license = properties.get("licenseConcluded") or properties.get("concluded_license")

        # 1. Declared License のリレーション生成
        dec_lic_uri = license_target(declared_license)
        dec_rel_id = f"{base_ns}#SPDXRef-Relationship-DeclaredLicense-{idx}"
        license_relationship_ids.append(dec_rel_id)
        
        graph_nodes.append({
            "creationInfo": creation_info_id,
            "type": "Relationship",
            "spdxId": dec_rel_id,
            "from": pkg_id,
            "to": [dec_lic_uri],
            "relationshipType": "hasDeclaredLicense"
        })

        # 2. Concluded License のリレーション生成
        con_lic_uri = license_target(concluded_license)
        con_rel_id = f"{base_ns}#SPDXRef-Relationship-ConcludedLicense-{idx}"
        license_relationship_ids.append(con_rel_id)
        
        graph_nodes.append({
            "creationInfo": creation_info_id,
            "type": "Relationship",
            "spdxId": con_rel_id,
            "from": pkg_id,
            "to": [con_lic_uri],
            "relationshipType": "hasConcludedLicense"
        })

        # --- ハッシュ (verifiedUsing プロパティに変更し、Hash クラスオブジェクトとしてネスト) ---
        checksums = properties.get("checksums", [])
        hashes_list = []
        if checksums:
            for cs in checksums:
                if not (cs.get("algorithm") or "").strip():
                    report["warnings"].append(
                        f"{pkg_id}: ハッシュの algorithm が空のため other とした（値: {str(cs.get('checksumValue', ''))[:16]}…）")
                algo = to_spdx3_hash_algorithm((cs.get("algorithm") or "").strip())
                val = cs.get("checksumValue", "")
                if isinstance(val, str) and val.strip() and val.strip().upper() not in ("NOASSERTION", "NONE"):
                    hashes_list.append({
                        "type": "Hash",
                        "algorithm": algo,
                        "hashValue": val
                    })
        
        # チェックサムが無いときは、ダミーを入れず、プロパティを出力しない
        if hashes_list:
            software_pkg["verifiedUsing"] = hashes_list

        # --- packageUrl（purl）と CPE ---
        # purl は software_packageUrl、CPE は externalIdentifier（cpe22 / cpe23）に出力する。
        # どちらも無いときは、ダミーを入れず、出力しない
        external_refs = properties.get("externalRefs", []) or []
        purl_val = None
        cpe_identifiers = []

        for ref in external_refs:
            ref_type = (ref.get("referenceType", "") or "").lower()
            ref_locator = (ref.get("referenceLocator", "") or "").strip()
            if not ref_locator:
                continue
            if ref_type == "purl" or ref_locator.startswith("pkg:"):
                if purl_val is None:
                    purl_val = ref_locator
            elif ref_type == "cpe23type" or ref_locator.startswith("cpe:2.3:"):
                cpe_identifiers.append(("cpe23", ref_locator))
            elif ref_type == "cpe22type" or ref_locator.startswith("cpe:/"):
                cpe_identifiers.append(("cpe22", ref_locator))
            else:
                report["unexported_external_refs"][ref.get("referenceType", "") or "(none)"] += 1

        if not purl_val:
            candidate = properties.get("packageUrl") or properties.get("purl")
            if isinstance(candidate, str) and candidate.startswith("pkg:"):
                purl_val = candidate

        if purl_val:
            software_pkg["software_packageUrl"] = purl_val
        if cpe_identifiers:
            software_pkg["externalIdentifier"] = [
                {
                    "type": "ExternalIdentifier",
                    "externalIdentifierType": id_type,
                    "identifier": identifier
                }
                for id_type, identifier in cpe_identifiers
            ]

        # --- copyrightText ---
        copyright_text = properties.get("copyrightText") or properties.get("copyright")
        if copyright_text:
            software_pkg["software_copyrightText"] = copyright_text
        else:
            software_pkg["software_copyrightText"] = "NOASSERTION"

        # --- downloadLocation / homePage / summary / comment ---
        # filesAnalyzed に対応する 3.0.1 のプロパティはないため、出力しない
        download_location = _meaningful_uri(properties.get("downloadLocation"))
        if download_location:
            software_pkg["software_downloadLocation"] = download_location

        home_page = _meaningful_uri(properties.get("homepage"))
        if home_page:
            software_pkg["software_homePage"] = home_page

        summary_text = _meaningful_text(properties.get("summary"))
        if summary_text:
            software_pkg["summary"] = summary_text

        comment_text = _meaningful_text(properties.get("comment"))
        if comment_text:
            software_pkg["comment"] = comment_text

        # サプライヤー（suppliedBy は単一）と作成者（originatedBy は配列）
        supplier_id = parse_and_create_actor(properties.get("supplier"), "Organization")
        if supplier_id:
            software_pkg["suppliedBy"] = supplier_id

        originator_id = parse_and_create_actor(properties.get("originator"), "Organization")
        if originator_id:
            software_pkg["originatedBy"] = [originator_id]

        graph_nodes.append(software_pkg)

    # 5. 抽出ライセンス情報 (hasExtractedLicensingInfos) の CustomLicense ノード変換 【新規追加】
    custom_license_ids = []
    for idx, lic_node in enumerate(licenses_to_process):
        lic_props = getattr(lic_node, "properties", {})
        lic_id = lic_props.get("licenseId", "") or getattr(lic_node, "spdx_id", "") or f"LicenseRef-Custom-{idx}"
        
        if not lic_id.startswith("http"):
            lic_id_uri = f"{base_ns}#{lic_id}"
        else:
            lic_id_uri = lic_id

        custom_license_ids.append(lic_id_uri)
        
        lic_name = lic_props.get("name", "") or lic_node.name.replace("📜 ", "")
        extracted_text = lic_props.get("extractedText", "")
        comment = lic_props.get("comment", "")

        custom_license_obj = {
            "creationInfo": creation_info_id,
            "type": "expandedlicensing_CustomLicense",
            "spdxId": lic_id_uri,
            "name": lic_name if lic_name else "Custom License"
        }

        # simplelicensing_licenseText は CustomLicense の必須プロパティ
        custom_license_obj["simplelicensing_licenseText"] = extracted_text or ""
        
        if comment:
            custom_license_obj["comment"] = comment

        graph_nodes.append(custom_license_obj)

    # 6. 依存関係リレーションシップノード（type: "Relationship"）の動的生成と追加
    # SHACL は Relationship の from / to が「文書内の Element」であることを求める。
    # 出力した要素（パッケージ・文書本体）に解決できない端（ファイル、NOASSERTION、NONE、dangling）を持つ関係は出力しない
    document_id = f"{base_ns}#SPDXRef-DOCUMENT"
    exportable_ids = set(package_ids) | {document_id}

    def _to_iri(raw):
        raw = (raw or "").strip()
        if not raw:
            return ""
        return raw if raw.startswith("http") else f"{base_ns}#{raw}"

    dependency_relationship_ids = []
    for idx, rel_node in enumerate(relationships_to_process):
        rel_props = getattr(rel_node, "properties", {})
        
        el_id = rel_props.get("spdxElementId", "")
        rel_id = rel_props.get("relatedSpdxElement", "")
        rel_type_raw = rel_props.get("relationshipType", "dependsOn")

        if _to_iri(el_id) not in exportable_ids or _to_iri(rel_id) not in exportable_ids:
            report["warnings"].append(
                f"関係の端が出力した要素に無いため、関係を出力しなかった: {rel_type_raw} {el_id} -> {rel_id}")
            continue
        
        # IDのURI形式への正規化
        if el_id and not el_id.startswith("http"):
            el_id = f"{base_ns}#{el_id}"
        if rel_id and not rel_id.startswith("http"):
            rel_id = f"{base_ns}#{rel_id}"
            
        rel_node_id = f"{base_ns}#SPDXRef-Relationship-Dependency-{idx}"
        dependency_relationship_ids.append(rel_node_id)
        
        # camelCase（3.0.1 語彙）への変換。語彙にないものは "other"
        rel_type = to_spdx3_relationship_type(rel_type_raw)

        relationship_obj = {
            "creationInfo": creation_info_id,
            "type": "Relationship",
            "spdxId": rel_node_id,
            "from": el_id,
            "to": [rel_id] if rel_id else [],
            "relationshipType": rel_type
        }
        if rel_type == "other" and str(rel_type_raw).lower() != "other":
            relationship_obj["comment"] = f"Original relationshipType: {rel_type_raw}"
            report["warnings"].append(
                f"関係タイプ {rel_type_raw!r} は 3.0.1 の語彙に変換できないため、other にした: {el_id} -> {rel_id}")
        graph_nodes.append(relationship_obj)

    # 7. Sbom（ドキュメント本体）クラスの構築（document_id は手順 6 の前で定義済み）
    
    # すべての作成された要素（Package、依存用Rel、ライセンス用Rel、カスタムライセンス）を包含
    all_element_ids = (package_ids + dependency_relationship_ids + license_relationship_ids
                       + custom_license_ids + list(license_expression_ids.values()))
    
    spdx_sbom = {
        "creationInfo": creation_info_id,
        "type": "software_Sbom",
        "spdxId": document_id,
        "name": doc_name,
        "rootElement": [root_package_id] if root_package_id else [],
        "element": all_element_ids
    }
    if sbom_type_val in VALID_SBOM_TYPES:
        spdx_sbom["software_sbomType"] = [sbom_type_val]
    else:
        spdx_sbom["software_sbomType"] = ["analyzed"]
    
    if user_comment:
        spdx_sbom["comment"] = user_comment
    
    # Sbom オブジェクトをグラフの先頭に挿入
    graph_nodes.insert(0, spdx_sbom)

    # 7b. SpdxDocument（dataLicense を持てるのは SpdxDocument だけ）
    # dataLicense の範囲は AnyLicenseInfo なので、ライセンス式の要素を指す。
    # ※ rootElement / element の持たせ方は SHACL で検証済
    spdx_document_id = f"{base_ns}/document0"
    data_license_target = license_target(data_license_raw)
    spdx_document = {
        "creationInfo": creation_info_id,
        "type": "SpdxDocument",
        "spdxId": spdx_document_id,
        "name": doc_name,
        "dataLicense": data_license_target,
        "rootElement": [document_id],
        "element": [document_id] + all_element_ids
        + [v for v in license_expression_ids.values() if v not in all_element_ids]
    }
    graph_nodes.insert(0, spdx_document)
    
    # 8. 最終的な JSON-LD 構造の組み立て
    spdx3_data = {
        "@context": "https://spdx.org/rdf/3.0.1/spdx-context.jsonld",
        "@graph": graph_nodes
    }
    
    # 9. ファイル書き出し
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(spdx3_data, f, ensure_ascii=False, indent=2)

    # 10. 変換レポート（出力しなかった情報を、呼び出し側が利用者に見せられるようにする）
    report["relationships"] = len(dependency_relationship_ids)
    report["license_relationships"] = len(license_relationship_ids)
    report["custom_licenses"] = len(custom_license_ids)
    report["license_expressions"] = len(license_expression_ids)
    report["agents"] = len(actors_map)
    report["document_id"] = spdx_document_id
    report["namespace"] = base_ns
    for key in ("unexported_properties", "unexported_external_refs", "unexported_nodes"):
        report[key] = dict(report[key])
    # 戻り値は常に空でない dict（従来の「真偽値を返す」呼び出し側でも、成功時は真になる）
    return report
