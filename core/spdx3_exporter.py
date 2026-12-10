# core/spdx3_exporter.py
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 SBOMcraft Project
"""
SBOMcraft の内部ツリー（SPDX 2.3）から SPDX 3.0.1 JSON-LD を作る（Qt 非依存）。

変換規則は、公式の「SPDX v2.3 → v3.0 の差分」ページ
(https://spdx.github.io/using/diff/v2.3-v3.0/) と 3.0.1 の JSON Schema に従う。
ファイル（File）・スニペット・注釈（Annotation）・externalDocumentRefs は未対応で、
変換レポートの「出力しなかった情報」に数える。
"""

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

# SPDX 3.0.1 の LifecycleScopeType 公式語彙
VALID_LIFECYCLE_SCOPES = {"build", "design", "development", "other", "runtime", "test"}

# SPDX 3.0.1 の ExternalRefType 公式語彙（JSON Schema の enum）
VALID_EXTERNAL_REF_TYPES = {
    "altDownloadLocation", "altWebPage", "binaryArtifact", "bower", "buildMeta", "buildSystem",
    "certificationReport", "chat", "componentAnalysisReport", "cwe", "documentation",
    "dynamicAnalysisReport", "eolNotice", "exportControlAssessment", "funding", "issueTracker",
    "license", "mailingList", "mavenCentral", "metrics", "npm", "nuget", "other",
    "privacyAssessment", "productMetadata", "purchaseOrder", "qualityAssessmentReport",
    "releaseHistory", "releaseNotes", "riskAssessment", "runtimeAnalysisReport",
    "secureSoftwareAttestation", "securityAdversaryModel", "securityAdvisory", "securityFix",
    "securityOther", "securityPenTestReport", "securityPolicy", "securityThreatModel",
    "socialMedia", "sourceArtifact", "staticAnalysisReport", "support", "vcs",
    "vulnerabilityDisclosureReport", "vulnerabilityExploitabilityAssessment",
}

# SPDX 3.0.1 の SoftwarePurpose 公式語彙
VALID_SOFTWARE_PURPOSES = {
    "application", "archive", "bom", "configuration", "container", "data", "device", "deviceDriver",
    "diskImage", "documentation", "evidence", "executable", "file", "filesystemImage", "firmware",
    "framework", "install", "library", "manifest", "model", "module", "operatingSystem", "other",
    "patch", "platform", "requirement", "source", "specification", "test",
}

# ライセンスの「主張なし」「なし」を表す SPDX 3.0.1 の予約個体（ExpandedLicensing の IndividualLicensingInfo）
# 仕様ページ: model/ExpandedLicensing/Individuals/NoAssertionLicense（NoneLicense は同じ形と想定）
# ※ SHACL で検証済
NO_ASSERTION_LICENSE_IRI = "https://spdx.org/rdf/3.0.1/terms/ExpandedLicensing/NoAssertionLicense"
NONE_LICENSE_IRI = "https://spdx.org/rdf/3.0.1/terms/ExpandedLicensing/NoneLicense"

# Relationship の to に使う、Core の予約個体（2.3 の relatedSpdxElement が NOASSERTION / NONE のとき）
# ※ spdx3-validate（SHACL）での検証は未実施。問題があれば EMIT_NONE_ASSERTION_RELATIONSHIPS = False にする
NO_ASSERTION_ELEMENT_IRI = "https://spdx.org/rdf/3.0.1/terms/Core/NoAssertionElement"
NONE_ELEMENT_IRI = "https://spdx.org/rdf/3.0.1/terms/Core/NoneElement"
EMIT_NONE_ASSERTION_RELATIONSHIPS = True

_LICENSE_LIST_PREFIXES = ("https://spdx.org/licenses/", "http://spdx.org/licenses/")
_LICENSEREF_RE = re.compile(r"(?<![\w:.-])LicenseRef-[A-Za-z0-9.\-]+")
_SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")


# ---------------------------------------------------------------------------
# 日時・SBOM タイプ
# ---------------------------------------------------------------------------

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
    "downloadLocation", "homepage", "summary", "description", "sourceInfo", "comment",
    "copyrightText", "copyright", "attributionTexts",
    "licenseDeclared", "declared_license", "licenseConcluded", "concluded_license", "licenseComments",
    "checksums", "packageVerificationCode", "externalRefs", "packageUrl", "purl",
    "releaseDate", "builtDate", "validUntilDate", "primaryPackagePurpose",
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


# ---------------------------------------------------------------------------
# ハッシュ
# ---------------------------------------------------------------------------

def to_spdx3_hash_algorithm(algo):
    """SPDX 2.3 のチェックサムアルゴリズム名を 3.0.1 の HashAlgorithm 語彙に変換する。
    語彙にないものは "other" を返す。"""
    if not algo:
        return "other"      # アルゴリズムが不明なものを sha256 と偽らない
    if algo in VALID_HASH_ALGORITHMS:
        return algo
    key = algo.upper().replace("-", "").replace("_", "")
    return _HASH_ALGORITHM_MAP.get(key, "other")


# ---------------------------------------------------------------------------
# Relationship の型（公式の v2.3 → v3.0 対応表）
# ---------------------------------------------------------------------------

# 2.3 の型 → (3.0.1 の型, from と to を入れ替えるか, LifecycleScope または None)
_REL_MAP = {
    "AMENDS": ("amendedBy", True, None),
    "ANCESTOR_OF": ("ancestorOf", False, None),
    "BUILD_DEPENDENCY_OF": ("dependsOn", True, "build"),
    "BUILD_TOOL_OF": ("usesTool", True, "build"),
    "CONTAINED_BY": ("contains", True, None),
    "CONTAINS": ("contains", False, None),
    "COPY_OF": ("copiedTo", True, None),
    "DATA_FILE_OF": ("hasDataFile", True, None),
    "DEPENDENCY_MANIFEST_OF": ("hasDependencyManifest", True, None),
    "DEPENDENCY_OF": ("dependsOn", True, None),
    "DEPENDS_ON": ("dependsOn", False, None),
    "DESCENDANT_OF": ("descendantOf", False, None),
    "DESCRIBED_BY": ("describes", True, None),
    "DESCRIBES": ("describes", False, None),
    "DEV_DEPENDENCY_OF": ("dependsOn", True, "development"),
    "DEV_TOOL_OF": ("usesTool", True, "development"),
    "DISTRIBUTION_ARTIFACT": ("hasDistributionArtifact", False, None),
    "DOCUMENTATION_OF": ("hasDocumentation", True, None),
    "DYNAMIC_LINK": ("hasDynamicLink", False, None),
    "EXAMPLE_OF": ("hasExample", True, None),
    "EXPANDED_FROM_ARCHIVE": ("expandsTo", True, None),
    "FILE_ADDED": ("hasAddedFile", True, None),
    "FILE_DELETED": ("hasDeletedFile", True, None),
    "FILE_MODIFIED": ("modifiedBy", True, None),
    "GENERATED_FROM": ("generates", True, None),
    "GENERATES": ("generates", False, None),
    "HAS_PREREQUISITE": ("hasPrerequisite", False, None),
    "METAFILE_OF": ("hasMetadata", True, None),
    "OPTIONAL_COMPONENT_OF": ("hasOptionalComponent", True, None),
    "OPTIONAL_DEPENDENCY_OF": ("hasOptionalDependency", True, None),
    "OTHER": ("other", False, None),
    "PACKAGE_OF": ("packagedBy", True, None),
    "PATCH_APPLIED": ("patchedBy", True, None),
    "PATCH_FOR": ("patchedBy", True, None),
    "PREREQUISITE_FOR": ("hasPrerequisite", True, None),
    "PROVIDED_DEPENDENCY_OF": ("hasProvidedDependency", True, None),
    "REQUIREMENT_DESCRIPTION_FOR": ("hasRequirement", True, None),
    "RUNTIME_DEPENDENCY_OF": ("dependsOn", True, "runtime"),
    "SPECIFICATION_FOR": ("hasSpecification", True, None),
    "STATIC_LINK": ("hasStaticLink", False, None),
    "TEST_CASE_OF": ("hasTestCase", True, None),
    "TEST_DEPENDENCY_OF": ("dependsOn", True, "test"),
    "TEST_OF": ("hasTest", True, None),
    "TEST_TOOL_OF": ("usesTool", True, "test"),
    "VARIANT_OF": ("hasVariant", True, None),
}


def convert_relationship_type(raw):
    """2.3 の関係タイプを (3.0.1 の型, 親子を入れ替えるか, LifecycleScope | None, 対応表にあったか) にする。
    対応表にも 3.0.1 の語彙にも無い型は ("other", False, None, False)。空は "dependsOn" とみなす。"""
    key = (raw or "").strip()
    if not key:
        return "dependsOn", False, None, True
    if key in VALID_RELATIONSHIP_TYPES:                 # すでに 3.0.1 の表記
        return key, False, None, True
    mapped = _REL_MAP.get(key.upper().replace("-", "_"))
    if mapped:
        return mapped[0], mapped[1], mapped[2], True
    return "other", False, None, False


def to_spdx3_relationship_type(raw):
    """（互換用）関係タイプだけを返す。入れ替え・スコープが必要な型でも、型名だけを返す。"""
    return convert_relationship_type(raw)[0]


# ---------------------------------------------------------------------------
# Agent（Person / Organization / Tool / Agent / SoftwareAgent）
# ---------------------------------------------------------------------------

_AGENT_PREFIXES = {"person": "Person", "p": "Person", "organization": "Organization",
                   "tool": "Tool", "t": "Tool"}
_EMAIL_RE = re.compile(r"^(.*?)\s*[(<]\s*([^()<>\s@]+@[^()<>\s@]+)\s*[)>]\s*$", re.S)


def parse_agent(value):
    """2.3 の「Person: 名前 (メール)」形式の文字列を (種別, 名前, メール | None) にする。
    種別は Person / Organization / Tool、接頭辞が無い・未知なら Agent（推測で Organization にしない）。
    NOASSERTION / NONE / 空は None。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    kind, name = "Agent", text
    m = re.match(r"^([A-Za-z]+)\s*:\s*(.*)$", text, re.S)
    if m and m.group(1).lower() in _AGENT_PREFIXES:
        kind, name = _AGENT_PREFIXES[m.group(1).lower()], m.group(2).strip()
    if not name or name.upper() in ("NOASSERTION", "NONE"):
        return None
    email = None
    em = _EMAIL_RE.match(name)
    if em and em.group(1).strip():
        name, email = em.group(1).strip(), em.group(2)
    return kind, name, email


# ---------------------------------------------------------------------------
# 外部参照（externalRefs）
# ---------------------------------------------------------------------------

_REF_TYPE_MAP = {
    "url": "securityOther", "advisory": "securityAdvisory", "fix": "securityFix",
    "maven-central": "mavenCentral", "npm": "npm", "nuget": "nuget", "bower": "bower",
}


def to_spdx3_external_ref_type(ref_type, category=""):
    """2.3 の referenceType → (3.0.1 の externalRefType, 元の名前が失われるか)。"""
    key = (ref_type or "").strip().lower()
    if key in _REF_TYPE_MAP:
        return _REF_TYPE_MAP[key], False
    if (category or "").strip().upper() == "SECURITY":
        return "securityOther", True
    return "other", True


def classify_external_ref(ref):
    """2.3 の外部参照 1 件を (区分, locator) にする。
    区分: purl / cpe23 / cpe22 / swid / gitoid / swhid / ref（ExternalRef にする）。locator が空なら None。"""
    if not isinstance(ref, dict):
        return None
    rtype = (ref.get("referenceType") or "").strip()
    loc = (ref.get("referenceLocator") or "").strip()
    if not loc:
        return None
    low = rtype.lower()
    if low == "purl" or loc.startswith("pkg:"):
        return "purl", loc
    if low == "cpe23type" or loc.startswith("cpe:2.3:"):
        return "cpe23", loc
    if low == "cpe22type" or loc.startswith("cpe:/"):
        return "cpe22", loc
    if low == "swid":
        return "swid", loc
    if low == "gitoid":
        return "gitoid", loc
    if low == "swh":
        return "swhid", loc
    return "ref", loc


_IDENTIFIER_TYPE = {"purl": "packageUrl", "cpe23": "cpe23", "cpe22": "cpe22", "swid": "swid"}


def normalize_license_list_version(value):
    """licenseListVersion（例: 3.25）を SemVer（3.25.0）にする。できなければ None。"""
    v = (str(value).strip() if value is not None else "")
    if re.match(r"^\d+\.\d+$", v):
        v += ".0"
    return v if _SEMVER_RE.match(v) else None


_PURPOSE_MAP = {
    "APPLICATION": "application", "FRAMEWORK": "framework", "LIBRARY": "library",
    "CONTAINER": "container", "OPERATING-SYSTEM": "operatingSystem", "DEVICE": "device",
    "FIRMWARE": "firmware", "SOURCE": "source", "ARCHIVE": "archive", "FILE": "file",
    "INSTALL": "install", "OTHER": "other",
}

# 日付の対応: 2.3 のプロパティ → 3.0.1 のプロパティ
_DATE_PROPS = {"releaseDate": "releaseTime", "builtDate": "builtTime", "validUntilDate": "validUntilTime"}


# ---------------------------------------------------------------------------
# 変換本体
# ---------------------------------------------------------------------------

def convert_node_to_spdx3(root_node, output_path: str, meta_data: dict = None):
    """
    SBOMcraftの内部ツリーデータを走査し、
    SPDX 3.0.1 の正式仕様（Core / Software / ExpandedLicensing / SimpleLicensing プロファイル）に準拠した
    JSON-LD データを構築して output_path に書き出す。変換レポート（dict）を返す。
    """
    if meta_data is None:
        meta_data = {}

    # 1. メタデータの取得
    doc_name = meta_data.get("document_name", "SBOM-Document")
    creator_str = meta_data.get("creator", "Organization: Unknown")
    tool_str = meta_data.get("tool_name", "Tool: SBOMcraft-v1.0")
    extra_creators = [c for c in (meta_data.get("creators") or []) if isinstance(c, str)]
    created_raw = meta_data.get("created")
    created = normalize_created(created_raw)
    report = {
        "packages": 0, "relationships": 0, "license_relationships": 0,
        "custom_licenses": 0, "license_expressions": 0, "agents": 0,
        "relationships_swapped": 0, "relationships_scoped": 0,
        "unexported_properties": Counter(),
        "unexported_external_refs": Counter(),
        "unexported_nodes": Counter(),
        "unexported_document_properties": Counter(),
        "warnings": [],
    }
    warnings = report["warnings"]
    if created_raw and parse_created_strict(created_raw) is None:
        warnings.append(f"created を解析できないため、現在時刻に置き換えた: {created_raw!r}")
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

    root_props = getattr(root_node, "properties", None)
    root_props = root_props if isinstance(root_props, dict) else {}
    ci = root_props.get("creationInfo")
    ci = ci if isinstance(ci, dict) else {}
    list_version_raw = meta_data.get("license_list_version") or ci.get("licenseListVersion")
    license_list_version = normalize_license_list_version(list_version_raw) if list_version_raw else None
    if list_version_raw and license_list_version is None:
        warnings.append(f"licenseListVersion を SemVer にできないため、出力しなかった: {list_version_raw!r}")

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
    actors_map = {}      # (型, 名前, メール) -> 要素の ID
    used_actor_ids = set()

    def make_agent(actor_input, as_software_agent=False):
        """2.3 の「種別: 名前」文字列から Agent 要素を作り、その ID を返す。NOASSERTION などは None。
        as_software_agent=True のとき、Tool は SoftwareAgent にする（suppliedBy / originatedBy は Agent 限定のため）"""
        parsed = parse_agent(actor_input)
        if parsed is None:
            return None
        kind, name, email = parsed
        if kind == "Tool" and as_software_agent:
            kind = "SoftwareAgent"
            warnings.append(f"supplier / originator が Tool のため SoftwareAgent として出力した: {name}")
        key = (kind, name, email)
        if key in actors_map:
            return actors_map[key]

        # IRI に使えない文字を置換し、型を含めて ID を作る。衝突したら連番を付ける
        safe_name = re.sub(r"[^A-Za-z0-9.\-]+", "-", name).strip("-") or "agent"
        base_id = f"{base_ns}#SPDXRef-Actor-{kind}-{safe_name}"
        actor_id = base_id
        n = 2
        while actor_id in used_actor_ids:
            actor_id = f"{base_id}-{n}"
            n += 1
        used_actor_ids.add(actor_id)
        actors_map[key] = actor_id

        node = {"creationInfo": creation_info_id, "type": kind, "spdxId": actor_id, "name": name}
        if email:
            node["externalIdentifier"] = [{"type": "ExternalIdentifier",
                                           "externalIdentifierType": "email", "identifier": email}]
        graph_nodes.append(node)
        return actor_id

    # 作成者・ツール: ダイアログの値を先頭に、元の creators の残りも加える（重複は同じ要素にまとまる）
    created_by_ids, created_using_ids = [], []

    def add_unique(lst, value):
        if value and value not in lst:
            lst.append(value)

    add_unique(created_by_ids, make_agent(creator_str))
    tool_parsed = parse_agent(tool_str)
    if tool_parsed is not None and tool_parsed[0] != "Tool":      # 接頭辞無しのツール名は Tool とみなす
        tool_str = f"Tool: {tool_parsed[1]}"
    add_unique(created_using_ids, make_agent(tool_str))
    for extra in extra_creators:
        parsed = parse_agent(extra)
        if parsed is None:
            continue
        agent_id = make_agent(extra)
        add_unique(created_using_ids if parsed[0] == "Tool" else created_by_ids, agent_id)

    if not created_by_ids:
        # 3.0.1 では createdBy が 1 件以上必須（JSON Schema・SHACL とも違反になる）。無効なファイルを黙って書かない
        raise ValueError(
            "作成者（createdBy）が空です。SPDX 3.0.1 では 1 件以上が必須です"
            "（NOASSERTION / NONE は作成者に使えません）")

    # CreationInfo ノード自体の定義
    graph_nodes.append({
        "type": "CreationInfo",
        "@id": creation_info_id,
        "specVersion": "3.0.1",
        "created": created,
        "createdBy": created_by_ids,
        "createdUsing": created_using_ids,
    })

    # 4. ツリーからパッケージノード、リレーションシップノード、および抽出ライセンスノードを収集
    packages_to_process = []
    relationships_to_process = []
    licenses_to_process = []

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
        elif node_type == "licenses":
            licenses_to_process.append(node)

        for child in getattr(node, "children", []):
            collect_nodes(child)

    if root_node:
        collect_nodes(root_node)
        # 専用ノードを持たない文書直下のキー（snippets / annotations / externalDocumentRefs など）は未対応
        for key, value in (getattr(root_node, "extra_sections", None) or {}).items():
            n = len(value) if isinstance(value, (list, dict)) else 1
            if n:
                report["unexported_document_properties"][key] += n

    package_ids = []
    license_relationship_ids = []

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
            expr_node = {
                "creationInfo": creation_info_id,
                "type": "simplelicensing_LicenseExpression",
                "spdxId": expr_id,
                "simplelicensing_licenseExpression": lic,
            }
            # 式の中の LicenseRef-xxx が文書内のカスタムライセンスなら、IRI との対応を付ける
            id_map = []
            for ref in dict.fromkeys(_LICENSEREF_RE.findall(lic)):
                if f"{base_ns}#{ref}" in custom_license_id_set:
                    id_map.append({"type": "DictionaryEntry", "key": ref, "value": f"{base_ns}#{ref}"})
            if id_map:
                expr_node["simplelicensing_customIdToUri"] = id_map
            if license_list_version:
                expr_node["simplelicensing_licenseListVersion"] = license_list_version
            graph_nodes.append(expr_node)
        return license_expression_ids[lic]

    for idx, pkg in enumerate(packages_to_process):
        properties = getattr(pkg, "properties", {})

        pkg_id = properties.get("SPDXID", "") or getattr(pkg, "spdx_id", "") or f"{base_ns}#SPDXRef-Package-{idx}"
        if not pkg_id.startswith("http"):
            pkg_id = f"{base_ns}#{pkg_id}"

        package_ids.append(pkg_id)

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
            "spdxId": pkg_id,
        }
        if _meaningful_text(pkg_name):
            software_pkg["name"] = pkg_name
        if _meaningful_text(pkg_version):
            software_pkg["software_packageVersion"] = pkg_version

        # --- ライセンス処理 (SPDX 3.0 準拠: 独立した Relationship ノードとして生成) ---
        declared_license = properties.get("licenseDeclared") or properties.get("declared_license")
        concluded_license = properties.get("licenseConcluded") or properties.get("concluded_license")
        license_comments = _meaningful_text(properties.get("licenseComments"))

        # 1. Declared License のリレーション生成
        dec_rel_id = f"{base_ns}#SPDXRef-Relationship-DeclaredLicense-{idx}"
        license_relationship_ids.append(dec_rel_id)
        graph_nodes.append({
            "creationInfo": creation_info_id,
            "type": "Relationship",
            "spdxId": dec_rel_id,
            "from": pkg_id,
            "to": [license_target(declared_license)],
            "relationshipType": "hasDeclaredLicense",
        })

        # 2. Concluded License のリレーション生成（licenseComments は、結論のコメントなのでこちらに付ける）
        con_rel_id = f"{base_ns}#SPDXRef-Relationship-ConcludedLicense-{idx}"
        license_relationship_ids.append(con_rel_id)
        con_rel = {
            "creationInfo": creation_info_id,
            "type": "Relationship",
            "spdxId": con_rel_id,
            "from": pkg_id,
            "to": [license_target(concluded_license)],
            "relationshipType": "hasConcludedLicense",
        }
        if license_comments:
            con_rel["comment"] = license_comments
        graph_nodes.append(con_rel)

        # --- ハッシュ・検証コード (verifiedUsing プロパティに Hash / PackageVerificationCode としてネスト) ---
        verified = []
        for cs in (properties.get("checksums") or []):
            if not isinstance(cs, dict):
                continue
            if not (cs.get("algorithm") or "").strip():
                warnings.append(
                    f"{pkg_id}: ハッシュの algorithm が空のため other とした（値: {str(cs.get('checksumValue', ''))[:16]}…）")
            algo = to_spdx3_hash_algorithm((cs.get("algorithm") or "").strip())
            val = cs.get("checksumValue", "")
            if isinstance(val, str) and val.strip() and val.strip().upper() not in ("NOASSERTION", "NONE"):
                verified.append({"type": "Hash", "algorithm": algo, "hashValue": val})
        pvc = properties.get("packageVerificationCode")
        if isinstance(pvc, dict) and _meaningful_text(pvc.get("packageVerificationCodeValue")):
            pvc_obj = {"type": "PackageVerificationCode", "algorithm": "sha1",
                       "hashValue": pvc["packageVerificationCodeValue"]}
            excluded = [x for x in (pvc.get("packageVerificationCodeExcludedFiles") or [])
                        if isinstance(x, str) and x.strip()]
            if excluded:
                pvc_obj["packageVerificationCodeExcludedFile"] = excluded
            verified.append(pvc_obj)
        # チェックサムが無いときは、ダミーを入れず、プロパティを出力しない
        if verified:
            software_pkg["verifiedUsing"] = verified

        # --- 外部参照: purl / CPE / swid → packageUrl・externalIdentifier、gitoid / swh → contentIdentifier、
        #     それ以外 → externalRef ---
        classified = []
        for ref in (properties.get("externalRefs") or []):
            c = classify_external_ref(ref)
            if c is None:
                report["unexported_external_refs"]["(locator なし)"] += 1
                continue
            classified.append((c[0], c[1], ref))

        purls = [x for x in classified if x[0] == "purl"]
        identifiers, content_ids, ext_refs = [], [], []
        for kind, loc, ref in classified:
            comment = _meaningful_text(ref.get("comment"))
            if kind == "purl" and len(purls) == 1 and not comment:
                software_pkg["software_packageUrl"] = loc        # 単独で comment が無い purl だけ packageUrl
            elif kind in _IDENTIFIER_TYPE:
                ident = {"type": "ExternalIdentifier", "externalIdentifierType": _IDENTIFIER_TYPE[kind],
                         "identifier": loc}
                if comment:
                    ident["comment"] = comment
                if ident not in identifiers:
                    identifiers.append(ident)
            elif kind in ("gitoid", "swhid"):
                content_ids.append({"type": "software_ContentIdentifier",
                                    "software_contentIdentifierType": kind,
                                    "software_contentIdentifierValue": loc})
            else:
                ref_type, lossy = to_spdx3_external_ref_type(ref.get("referenceType"), ref.get("referenceCategory"))
                notes = [comment] if comment else []
                if lossy:
                    notes.append(f"Original referenceType: {ref.get('referenceType') or '(none)'}")
                obj = {"type": "ExternalRef", "externalRefType": ref_type, "locator": [loc]}
                if notes:
                    obj["comment"] = "\n".join(notes)
                ext_refs.append(obj)

        if "software_packageUrl" not in software_pkg and not purls:
            candidate = properties.get("packageUrl") or properties.get("purl")
            if isinstance(candidate, str) and candidate.startswith("pkg:"):
                software_pkg["software_packageUrl"] = candidate
        if identifiers:
            software_pkg["externalIdentifier"] = identifiers
        if content_ids:
            software_pkg["software_contentIdentifier"] = content_ids
        if ext_refs:
            software_pkg["externalRef"] = ext_refs

        # --- copyrightText ---
        copyright_text = properties.get("copyrightText") or properties.get("copyright")
        if copyright_text:
            software_pkg["software_copyrightText"] = copyright_text
        else:
            software_pkg["software_copyrightText"] = "NOASSERTION"

        # --- downloadLocation / homePage / summary / description / sourceInfo / comment ---
        # filesAnalyzed に対応する 3.0.1 のプロパティはないため、出力しない
        download_location = _meaningful_uri(properties.get("downloadLocation"))
        if download_location:
            software_pkg["software_downloadLocation"] = download_location

        home_page = _meaningful_uri(properties.get("homepage"))
        if home_page:
            software_pkg["software_homePage"] = home_page

        for src_key, dst_key in (("summary", "summary"), ("description", "description"),
                                 ("sourceInfo", "software_sourceInfo"), ("comment", "comment")):
            text = _meaningful_text(properties.get(src_key))
            if text:
                software_pkg[dst_key] = text

        attributions = [x for x in (properties.get("attributionTexts") or []) if _meaningful_text(x)]
        if attributions:
            software_pkg["software_attributionText"] = attributions

        # --- 日付（releaseDate / builtDate / validUntilDate → *Time） ---
        for src_key, dst_key in _DATE_PROPS.items():
            raw = properties.get(src_key)
            if _is_empty_value(raw):
                continue
            norm = parse_created_strict(raw)
            if norm:
                software_pkg[dst_key] = norm
            else:
                warnings.append(f"{pkg_id}: {src_key} を日時として解析できないため出力しなかった: {raw!r}")

        # --- primaryPackagePurpose → software_primaryPurpose ---
        purpose_raw = properties.get("primaryPackagePurpose")
        if not _is_empty_value(purpose_raw):
            purpose = _PURPOSE_MAP.get(str(purpose_raw).strip().upper())
            if purpose:
                software_pkg["software_primaryPurpose"] = purpose
            else:
                warnings.append(f"{pkg_id}: primaryPackagePurpose {purpose_raw!r} は 3.0.1 の語彙に変換できないため出力しなかった")

        # サプライヤー（suppliedBy は単一）と作成者（originatedBy は配列）
        supplier_id = make_agent(properties.get("supplier"), as_software_agent=True)
        if supplier_id:
            software_pkg["suppliedBy"] = supplier_id

        originator_id = make_agent(properties.get("originator"), as_software_agent=True)
        if originator_id:
            software_pkg["originatedBy"] = [originator_id]

        graph_nodes.append(software_pkg)

    # 5. 抽出ライセンス情報 (hasExtractedLicensingInfos) の CustomLicense ノード変換
    custom_license_ids = []
    for idx, lic_node in enumerate(licenses_to_process):
        lic_props = getattr(lic_node, "properties", {})
        lic_id = lic_props.get("licenseId", "") or getattr(lic_node, "spdx_id", "") or f"LicenseRef-Custom-{idx}"

        lic_id_uri = lic_id if lic_id.startswith("http") else f"{base_ns}#{lic_id}"
        custom_license_ids.append(lic_id_uri)

        lic_name = lic_props.get("name", "") or lic_node.name.replace("📜 ", "")
        extracted_text = lic_props.get("extractedText", "")
        comment = lic_props.get("comment", "")

        custom_license_obj = {
            "creationInfo": creation_info_id,
            "type": "expandedlicensing_CustomLicense",
            "spdxId": lic_id_uri,
            "name": lic_name if lic_name else "Custom License",
            # simplelicensing_licenseText は CustomLicense の必須プロパティ
            "simplelicensing_licenseText": extracted_text or "",
        }
        if comment:
            custom_license_obj["comment"] = comment
        see_also = [x for x in (lic_props.get("seeAlsos") or []) if _meaningful_text(x)]
        if see_also:
            custom_license_obj["expandedlicensing_seeAlso"] = see_also
        graph_nodes.append(custom_license_obj)

    # 6. 依存関係リレーションシップノードの生成
    # SHACL は Relationship の from / to が「文書内の Element」であることを求める。
    # 出力した要素（パッケージ・文書本体）に解決できない端（ファイル、dangling）を持つ関係は出力しない。
    # relatedSpdxElement が NOASSERTION / NONE の関係は、completeness と予約個体で表す。
    document_id = f"{base_ns}#SPDXRef-DOCUMENT"
    exportable_ids = set(package_ids) | {document_id}

    def _to_iri(raw):
        raw = (raw or "").strip()
        if not raw:
            return ""
        return raw if raw.startswith("http") else f"{base_ns}#{raw}"

    dependency_relationship_ids = []
    described_targets = []          # SPDXRef-DOCUMENT が DESCRIBES する要素（ルート要素の候補）

    for idx, rel_node in enumerate(relationships_to_process):
        rel_props = getattr(rel_node, "properties", {})

        el_raw = rel_props.get("spdxElementId", "")
        rl_raw = rel_props.get("relatedSpdxElement", "")
        rel_type_raw = rel_props.get("relationshipType", "")
        rel_comment = _meaningful_text(rel_props.get("comment"))

        rel_type, swap, scope, known = convert_relationship_type(rel_type_raw)
        from_iri, to_iri = _to_iri(el_raw), _to_iri(rl_raw)
        label = f"{rel_type_raw} {el_raw} -> {rl_raw}"

        # ルート要素の候補（2.3 の DESCRIBES / DESCRIBED_BY で文書から指された要素）
        upper = str(rel_type_raw or "").strip().upper()
        if upper == "DESCRIBES" and from_iri == document_id:
            described_targets.append(to_iri)
        elif upper == "DESCRIBED_BY" and to_iri == document_id:
            described_targets.append(from_iri)

        completeness = None
        sentinel = (rl_raw or "").strip().upper()
        if sentinel in ("NONE", "NOASSERTION"):
            if not EMIT_NONE_ASSERTION_RELATIONSHIPS or swap or from_iri not in exportable_ids:
                warnings.append(f"関係の端が出力した要素に無いため、関係を出力しなかった: {label}")
                continue
            completeness = "complete" if sentinel == "NONE" else "noAssertion"
            to_iri = NONE_ELEMENT_IRI if sentinel == "NONE" else NO_ASSERTION_ELEMENT_IRI
        else:
            if from_iri not in exportable_ids or to_iri not in exportable_ids:
                warnings.append(f"関係の端が出力した要素に無いため、関係を出力しなかった: {label}")
                continue
            if swap:
                from_iri, to_iri = to_iri, from_iri
                report["relationships_swapped"] += 1

        rel_node_id = f"{base_ns}#SPDXRef-Relationship-Dependency-{idx}"
        dependency_relationship_ids.append(rel_node_id)

        relationship_obj = {
            "creationInfo": creation_info_id,
            "type": "LifecycleScopedRelationship" if scope else "Relationship",
            "spdxId": rel_node_id,
            "from": from_iri,
            "to": [to_iri],
            "relationshipType": rel_type,
        }
        if scope:
            relationship_obj["scope"] = scope
            report["relationships_scoped"] += 1
        if completeness:
            relationship_obj["completeness"] = completeness

        notes = [rel_comment] if rel_comment else []
        if not known:
            notes.append(f"Original relationshipType: {rel_type_raw}")
            warnings.append(f"関係タイプ {rel_type_raw!r} は 3.0.1 の語彙に変換できないため、other にした: "
                            f"{el_raw} -> {rl_raw}")
        if notes:
            relationship_obj["comment"] = "\n".join(notes)
        graph_nodes.append(relationship_obj)

    # 2.3 の documentDescribes は DESCRIBES 関係と同じ意味。対応する関係が無いものは describes として出力する
    already_described = set(described_targets)
    doc_describes = root_props.get("documentDescribes")
    for i, target_raw in enumerate(doc_describes if isinstance(doc_describes, list) else []):
        target = _to_iri(target_raw if isinstance(target_raw, str) else "")
        if not target:
            continue
        if target not in exportable_ids:
            warnings.append(f"documentDescribes の宛先が出力した要素に無いため、出力しなかった: {target_raw}")
            continue
        described_targets.append(target)
        if target in already_described:
            continue
        already_described.add(target)
        rel_node_id = f"{base_ns}#SPDXRef-Relationship-DocumentDescribes-{i}"
        dependency_relationship_ids.append(rel_node_id)
        graph_nodes.append({
            "creationInfo": creation_info_id,
            "type": "Relationship",
            "spdxId": rel_node_id,
            "from": document_id,
            "to": [target],
            "relationshipType": "describes",
        })

    # 7. Sbom（ドキュメント本体）クラスの構築（document_id は手順 6 の前で定義済み）
    # ルート要素: 文書が DESCRIBES するパッケージ（documentDescribes を含む）。無ければ先頭のパッケージ
    package_id_set = set(package_ids)
    root_ids = list(dict.fromkeys(t for t in described_targets if t in package_id_set))
    if not root_ids and package_ids:
        root_ids = [package_ids[0]]
        warnings.append("DESCRIBES / documentDescribes で示されたパッケージが無いため、先頭のパッケージをルート要素にした")
    report["root_elements"] = len(root_ids)

    # すべての作成された要素（Package、依存用Rel、ライセンス用Rel、カスタムライセンス）を包含
    all_element_ids = (package_ids + dependency_relationship_ids + license_relationship_ids
                       + custom_license_ids + list(license_expression_ids.values()))

    spdx_sbom = {
        "creationInfo": creation_info_id,
        "type": "software_Sbom",
        "spdxId": document_id,
        "name": doc_name,
        "rootElement": root_ids,
        "element": all_element_ids,
        "software_sbomType": [sbom_type_val if sbom_type_val in VALID_SBOM_TYPES else "analyzed"],
    }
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
        + [v for v in license_expression_ids.values() if v not in all_element_ids],
    }
    if user_comment:
        spdx_document["comment"] = user_comment
    graph_nodes.insert(0, spdx_document)

    # 8. 最終的な JSON-LD 構造の組み立て
    spdx3_data = {
        "@context": "https://spdx.org/rdf/3.0.1/spdx-context.jsonld",
        "@graph": graph_nodes,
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
    for key in ("unexported_properties", "unexported_external_refs", "unexported_nodes",
                "unexported_document_properties"):
        report[key] = dict(report[key])
    # 戻り値は常に空でない dict（従来の「真偽値を返す」呼び出し側でも、成功時は真になる）
    return report
