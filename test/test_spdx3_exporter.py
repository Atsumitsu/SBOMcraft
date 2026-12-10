# test/test_spdx3_exporter.py
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 XZ Manj
"""core/spdx3_exporter.py の単体テスト（Qt 不要）。 実行: python -m unittest discover -s test -v

JSON Schema / SHACL の検証（check-jsonschema, spdx3-validate）の代わりに、
出力に現れる列挙値を公式語彙と照合し、参照先 ID の存在を確認する。
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import spdx3_exporter as ex

NS = "http://spdx.org/spdxdocs/Test-1"
BASE = NS + "-specv3"
META = {"document_name": "Test", "creator": "Person: Taro Yamada", "tool_name": "Tool: T-1.0",
        "created": "2026-01-01T09:00:00+09:00", "document_namespace": NS}


class FakeNode:
    def __init__(self, node_type, properties=None, children=None, name=""):
        self.node_type = node_type
        self.properties = properties if properties is not None else {}
        self.children = children or []
        self.spdx_id = self.properties.get("SPDXID", "")
        self.name = name or self.properties.get("name", "")


def P(n, **extra):
    props = {"SPDXID": f"SPDXRef-{n}", "name": n, "versionInfo": "1.0"}
    props.update(extra)
    return FakeNode("package", props)


def R(a, b, typ="DEPENDS_ON", **extra):
    props = {"spdxElementId": a, "relationshipType": typ, "relatedSpdxElement": b}
    props.update(extra)
    return FakeNode("relationship", props)


def make_root(pkgs, rels=(), licenses=(), doc_props=None, extra_sections=None):
    root = FakeNode("document", dict(doc_props or {}), children=[
        FakeNode("document_info", {"name": "doc"}),
        FakeNode("packages_folder", children=list(pkgs)),
        FakeNode("relations_folder", children=list(rels)),
        FakeNode("category_folder", children=list(licenses)),
    ])
    root.extra_sections = dict(extra_sections or {})
    return root


class Base(unittest.TestCase):
    def convert(self, root, meta=None):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "o.jsonld")
            report = ex.convert_node_to_spdx3(root, path, meta_data={**META, **(meta or {})})
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        self.graph = data["@graph"]
        return report

    def by_type(self, t):
        return [n for n in self.graph if n.get("type") == t]

    def pkg(self, name):
        return next(n for n in self.graph if n.get("type") == "software_Package" and n.get("name") == name)

    def sid(self, n):
        return f"{BASE}#SPDXRef-{n}"

    def rels(self, *types):
        return [n for n in self.graph if n.get("type") in ("Relationship", "LifecycleScopedRelationship")
                and (not types or n["relationshipType"] in types)]


# ---------------------------------------------------------------------------

class RelationshipTypeTest(Base):
    def test_table_is_valid_vocabulary(self):
        for raw, (t, swap, scope) in ex._REL_MAP.items():
            self.assertIn(t, ex.VALID_RELATIONSHIP_TYPES, raw)
            self.assertTrue(scope is None or scope in ex.VALID_LIFECYCLE_SCOPES, raw)

    def test_conversion(self):
        c = ex.convert_relationship_type
        self.assertEqual(c("DEPENDS_ON"), ("dependsOn", False, None, True))
        self.assertEqual(c("DEPENDENCY_OF"), ("dependsOn", True, None, True))
        self.assertEqual(c("BUILD_DEPENDENCY_OF"), ("dependsOn", True, "build", True))
        self.assertEqual(c("TEST_TOOL_OF"), ("usesTool", True, "test", True))
        self.assertEqual(c("dependsOn"), ("dependsOn", False, None, True))      # すでに 3.0.1 の表記
        self.assertEqual(c("NO_SUCH"), ("other", False, None, False))
        self.assertEqual(c(""), ("dependsOn", False, None, True))
        self.assertEqual(ex.to_spdx3_relationship_type("CONTAINS"), "contains")

    def test_swap_and_scope_in_output(self):
        root = make_root([P("A"), P("B")], [R("SPDXRef-A", "SPDXRef-B", "BUILD_DEPENDENCY_OF", comment="why")])
        rep = self.convert(root)
        rel = self.rels("dependsOn")[0]
        self.assertEqual(rel["type"], "LifecycleScopedRelationship")
        self.assertEqual((rel["from"], rel["to"], rel["scope"]), (self.sid("B"), [self.sid("A")], "build"))
        self.assertEqual(rel["comment"], "why")
        self.assertEqual((rep["relationships_swapped"], rep["relationships_scoped"]), (1, 1))

    def test_unknown_type_becomes_other_with_comment_and_warning(self):
        root = make_root([P("A"), P("B")], [R("SPDXRef-A", "SPDXRef-B", "FOO_BAR", comment="c")])
        rep = self.convert(root)
        rel = self.rels("other")[0]
        self.assertIn("Original relationshipType: FOO_BAR", rel["comment"])
        self.assertIn("c", rel["comment"])
        self.assertTrue(any("FOO_BAR" in w for w in rep["warnings"]))

    def test_none_and_noassertion_use_completeness(self):
        root = make_root([P("A")], [R("SPDXRef-A", "NONE"), R("SPDXRef-A", "NOASSERTION")])
        self.convert(root)
        rels = self.rels("dependsOn")
        self.assertEqual([r["completeness"] for r in rels], ["complete", "noAssertion"])
        self.assertEqual(rels[0]["to"], [ex.NONE_ELEMENT_IRI])
        self.assertEqual(rels[1]["to"], [ex.NO_ASSERTION_ELEMENT_IRI])

    def test_none_target_with_swap_or_dangling_is_skipped(self):
        root = make_root([P("A")], [R("SPDXRef-A", "NONE", "DEPENDENCY_OF"), R("SPDXRef-Nope", "NONE"),
                                    R("SPDXRef-A", "SPDXRef-Nope")])
        rep = self.convert(root)
        self.assertEqual(self.rels("dependsOn"), [])
        self.assertEqual(len([w for w in rep["warnings"] if "出力しなかった" in w]), 3)

    def test_flag_off_skips_sentinel(self):
        old = ex.EMIT_NONE_ASSERTION_RELATIONSHIPS
        ex.EMIT_NONE_ASSERTION_RELATIONSHIPS = False
        try:
            self.convert(make_root([P("A")], [R("SPDXRef-A", "NONE")]))
            self.assertEqual(self.rels("dependsOn"), [])
        finally:
            ex.EMIT_NONE_ASSERTION_RELATIONSHIPS = old


class RootElementTest(Base):
    def test_root_from_describes(self):
        root = make_root([P("A"), P("B")], [R("SPDXRef-DOCUMENT", "SPDXRef-B", "DESCRIBES")])
        rep = self.convert(root)
        self.assertEqual(self.by_type("software_Sbom")[0]["rootElement"], [self.sid("B")])
        self.assertEqual(rep["root_elements"], 1)
        self.assertFalse(any("先頭" in w for w in rep["warnings"]))

    def test_root_from_described_by(self):
        root = make_root([P("A"), P("B")], [R("SPDXRef-B", "SPDXRef-DOCUMENT", "DESCRIBED_BY")])
        self.convert(root)
        self.assertEqual(self.by_type("software_Sbom")[0]["rootElement"], [self.sid("B")])

    def test_document_describes_adds_relationship_once(self):
        root = make_root([P("A"), P("B")], [R("SPDXRef-DOCUMENT", "SPDXRef-A", "DESCRIBES")],
                         doc_props={"documentDescribes": ["SPDXRef-A", "SPDXRef-B"]})
        self.convert(root)
        self.assertEqual(self.by_type("software_Sbom")[0]["rootElement"], [self.sid("A"), self.sid("B")])
        described = [(r["from"], r["to"][0]) for r in self.rels("describes")]
        self.assertEqual(sorted(described), sorted([(f"{BASE}#SPDXRef-DOCUMENT", self.sid("A")),
                                                    (f"{BASE}#SPDXRef-DOCUMENT", self.sid("B"))]))

    def test_fallback_to_first_package_with_warning(self):
        rep = self.convert(make_root([P("A"), P("B")]))
        self.assertEqual(self.by_type("software_Sbom")[0]["rootElement"], [self.sid("A")])
        self.assertTrue(any("先頭" in w for w in rep["warnings"]))

    def test_no_packages_has_empty_root(self):
        self.convert(make_root([]))
        self.assertEqual(self.by_type("software_Sbom")[0]["rootElement"], [])


class AgentTest(Base):
    def test_parse_agent(self):
        p = ex.parse_agent
        self.assertEqual(p("Organization: Example Corp"), ("Organization", "Example Corp", None))
        self.assertEqual(p("Person: Taro Yamada (taro@example.com)"), ("Person", "Taro Yamada", "taro@example.com"))
        self.assertEqual(p("Person: Jane <jane@example.com>"), ("Person", "Jane", "jane@example.com"))
        self.assertEqual(p("Tool: foo-1.0"), ("Tool", "foo-1.0", None))
        self.assertEqual(p("Foo Corp"), ("Agent", "Foo Corp", None))
        self.assertEqual(p("Foo: bar"), ("Agent", "Foo: bar", None))
        for v in ("NOASSERTION", "NONE", "Organization: NOASSERTION", "", None, "Person:  "):
            self.assertIsNone(p(v), v)

    def test_email_becomes_identifier_and_unknown_is_agent(self):
        root = make_root([P("A", supplier="Person: Taro (t@e.com)", originator="Acme")])
        self.convert(root)
        a = self.pkg("A")
        person = next(n for n in self.by_type("Person") if n["name"] == "Taro" and "externalIdentifier" in n)
        self.assertEqual(person["externalIdentifier"][0]["externalIdentifierType"], "email")
        self.assertEqual(a["suppliedBy"], person["spdxId"])
        agent = self.by_type("Agent")[0]
        self.assertEqual((agent["name"], a["originatedBy"]), ("Acme", [agent["spdxId"]]))

    def test_tool_supplier_becomes_software_agent(self):
        rep = self.convert(make_root([P("A", supplier="Tool: gen-1")]))
        sa = self.by_type("SoftwareAgent")[0]
        self.assertEqual(self.pkg("A")["suppliedBy"], sa["spdxId"])
        self.assertTrue(any("SoftwareAgent" in w for w in rep["warnings"]))

    def test_all_creators_are_output_and_deduplicated(self):
        meta = {"creators": ["Person: Taro Yamada", "Organization: Corp", "Tool: T-1.0", "Tool: Other-2", "Weird"]}
        self.convert(make_root([P("A")]), meta)
        ci = self.by_type("CreationInfo")[0]
        names = {n["spdxId"]: n["name"] for n in self.graph if "name" in n and n["type"] in
                 ("Person", "Organization", "Tool", "Agent")}
        self.assertEqual([names[i] for i in ci["createdBy"]], ["Taro Yamada", "Corp", "Weird"])
        self.assertEqual([names[i] for i in ci["createdUsing"]], ["T-1.0", "Other-2"])

    def test_noassertion_creator_still_fails(self):
        with self.assertRaises(ValueError):
            self.convert(make_root([P("A")]), {"creator": "NOASSERTION", "creators": []})

    def test_same_agent_is_shared(self):
        self.convert(make_root([P("A", supplier="Organization: X"), P("B", supplier="Organization: X")]))
        self.assertEqual(len([n for n in self.by_type("Organization")]), 1)


class ExternalRefTest(Base):
    @staticmethod
    def ref(t, loc, cat="OTHER", **extra):
        return {"referenceCategory": cat, "referenceType": t, "referenceLocator": loc, **extra}

    def test_single_purl_without_comment_is_package_url(self):
        self.convert(make_root([P("A", externalRefs=[self.ref("purl", "pkg:pypi/a@1")])]))
        a = self.pkg("A")
        self.assertEqual(a["software_packageUrl"], "pkg:pypi/a@1")
        self.assertNotIn("externalIdentifier", a)

    def test_multiple_purls_or_comment_use_external_identifier(self):
        self.convert(make_root([
            P("A", externalRefs=[self.ref("purl", "pkg:pypi/a@1"), self.ref("purl", "pkg:npm/a@1")]),
            P("B", externalRefs=[self.ref("purl", "pkg:pypi/b@1", comment="note")])]))
        a, b = self.pkg("A"), self.pkg("B")
        self.assertNotIn("software_packageUrl", a)
        self.assertEqual([i["identifier"] for i in a["externalIdentifier"]], ["pkg:pypi/a@1", "pkg:npm/a@1"])
        self.assertTrue(all(i["externalIdentifierType"] == "packageUrl" for i in a["externalIdentifier"]))
        self.assertEqual(b["externalIdentifier"][0]["comment"], "note")

    def test_cpe_swid_gitoid_swh(self):
        refs = [self.ref("cpe23Type", "cpe:2.3:a:v:p:1:*:*:*:*:*:*:*", "SECURITY"),
                self.ref("cpe22Type", "cpe:/a:v:p:1", "SECURITY"),
                self.ref("swid", "swid:1"),
                self.ref("gitoid", "gitoid:blob:sha1:abc", "PERSISTENT-ID"),
                self.ref("swh", "swh:1:cnt:abc", "PERSISTENT-ID")]
        self.convert(make_root([P("A", externalRefs=refs)]))
        a = self.pkg("A")
        self.assertEqual([i["externalIdentifierType"] for i in a["externalIdentifier"]], ["cpe23", "cpe22", "swid"])
        self.assertEqual([(c["software_contentIdentifierType"], c["software_contentIdentifierValue"])
                          for c in a["software_contentIdentifier"]],
                         [("gitoid", "gitoid:blob:sha1:abc"), ("swhid", "swh:1:cnt:abc")])

    def test_other_refs_become_external_ref(self):
        refs = [self.ref("url", "https://x", "SECURITY"), self.ref("advisory", "https://adv", "SECURITY", comment="c"),
                self.ref("fix", "https://fix", "SECURITY"), self.ref("maven-central", "g:a:1", "PACKAGE-MANAGER"),
                self.ref("npm", "n", "PACKAGE-MANAGER"), self.ref("custom", "zzz", "SECURITY"),
                self.ref("custom2", "yyy", "OTHER")]
        report = self.convert(make_root([P("A", externalRefs=refs)]))
        got = [(r["externalRefType"], r["locator"], r.get("comment")) for r in self.pkg("A")["externalRef"]]
        self.assertEqual(got, [("securityOther", ["https://x"], None), ("securityAdvisory", ["https://adv"], "c"),
                               ("securityFix", ["https://fix"], None), ("mavenCentral", ["g:a:1"], None),
                               ("npm", ["n"], None),
                               ("securityOther", ["zzz"], "Original referenceType: custom"),
                               ("other", ["yyy"], "Original referenceType: custom2")])
        for r in self.pkg("A")["externalRef"]:
            self.assertIn(r["externalRefType"], ex.VALID_EXTERNAL_REF_TYPES)
        self.assertEqual(report["unexported_external_refs"], {})

    def test_empty_locator_is_counted(self):
        report = self.convert(make_root([P("A", externalRefs=[self.ref("purl", "  ")])]))
        self.assertEqual(report["unexported_external_refs"], {"(locator なし)": 1})

    def test_package_url_property_fallback(self):
        self.convert(make_root([P("A", packageUrl="pkg:generic/a@1")]))
        self.assertEqual(self.pkg("A")["software_packageUrl"], "pkg:generic/a@1")


class PackageFieldTest(Base):
    def test_dates_purpose_text_fields(self):
        p = P("A", releaseDate="2026-01-31T09:00:00+09:00", builtDate="2026-01-30T00:00:00Z", validUntilDate="bad",
              primaryPackagePurpose="OPERATING-SYSTEM", description="d", sourceInfo="s",
              attributionTexts=["x", "", "y"], summary="sum", comment="cm")
        rep = self.convert(make_root([p]))
        a = self.pkg("A")
        self.assertEqual((a["releaseTime"], a["builtTime"]), ("2026-01-31T00:00:00Z", "2026-01-30T00:00:00Z"))
        self.assertNotIn("validUntilTime", a)
        self.assertTrue(any("validUntilDate" in w for w in rep["warnings"]))
        self.assertEqual(a["software_primaryPurpose"], "operatingSystem")
        self.assertEqual((a["description"], a["software_sourceInfo"], a["summary"], a["comment"]),
                         ("d", "s", "sum", "cm"))
        self.assertEqual(a["software_attributionText"], ["x", "y"])
        self.assertNotIn("description", rep["unexported_properties"])

    def test_purpose_map_is_valid_vocabulary(self):
        for v in ex._PURPOSE_MAP.values():
            self.assertIn(v, ex.VALID_SOFTWARE_PURPOSES)

    def test_unknown_purpose_warns(self):
        rep = self.convert(make_root([P("A", primaryPackagePurpose="WIDGET")]))
        self.assertNotIn("software_primaryPurpose", self.pkg("A"))
        self.assertTrue(any("WIDGET" in w for w in rep["warnings"]))

    def test_package_verification_code_and_hash(self):
        p = P("A", checksums=[{"algorithm": "SHA256", "checksumValue": "ab" * 32}],
              packageVerificationCode={"packageVerificationCodeValue": "cd" * 20,
                                       "packageVerificationCodeExcludedFiles": ["a.spdx"]})
        rep = self.convert(make_root([p]))
        v = self.pkg("A")["verifiedUsing"]
        self.assertEqual(v[0], {"type": "Hash", "algorithm": "sha256", "hashValue": "ab" * 32})
        self.assertEqual(v[1], {"type": "PackageVerificationCode", "algorithm": "sha1", "hashValue": "cd" * 20,
                                "packageVerificationCodeExcludedFile": ["a.spdx"]})
        self.assertNotIn("packageVerificationCode", rep["unexported_properties"])

    def test_hash_rules_kept(self):
        p = P("A", checksums=[{"algorithm": "", "checksumValue": "ab"}, {"algorithm": "SHA1", "checksumValue": "NONE"}])
        rep = self.convert(make_root([p]))
        self.assertEqual(self.pkg("A")["verifiedUsing"], [{"type": "Hash", "algorithm": "other", "hashValue": "ab"}])
        self.assertTrue(any("algorithm" in w for w in rep["warnings"]))

    def test_unexported_properties_still_reported(self):
        rep = self.convert(make_root([P("A", filesAnalyzed=False, packageFileName="a.zip", licenseInfoFromFiles=["MIT"],
                                        hasFiles=["SPDXRef-F"])]))
        self.assertEqual(set(rep["unexported_properties"]),
                         {"filesAnalyzed", "packageFileName", "licenseInfoFromFiles", "hasFiles"})

    def test_missing_name_version_and_copyright_rules_kept(self):
        node = FakeNode("package", {"SPDXID": "SPDXRef-X"})
        self.convert(make_root([node]))
        x = next(n for n in self.graph if n.get("type") == "software_Package")
        self.assertNotIn("name", x)
        self.assertNotIn("software_packageVersion", x)
        self.assertEqual(x["software_copyrightText"], "NOASSERTION")


class LicenseTest(Base):
    def lic_node(self, lid="LicenseRef-x", **extra):
        return FakeNode("licenses", {"licenseId": lid, "name": "X", "extractedText": "text", **extra})

    def test_license_comments_go_to_concluded_relationship(self):
        self.convert(make_root([P("A", licenseConcluded="MIT", licenseComments="because")]))
        con = self.rels("hasConcludedLicense")[0]
        dec = self.rels("hasDeclaredLicense")[0]
        self.assertEqual(con["comment"], "because")
        self.assertNotIn("comment", dec)

    def test_custom_id_to_uri_in_compound_expression(self):
        root = make_root([P("A", licenseConcluded="MIT AND LicenseRef-x", licenseDeclared="LicenseRef-x")],
                         licenses=[self.lic_node()])
        self.convert(root)
        expr = next(n for n in self.by_type("simplelicensing_LicenseExpression")
                    if n["simplelicensing_licenseExpression"] == "MIT AND LicenseRef-x")
        self.assertEqual(expr["simplelicensing_customIdToUri"],
                         [{"type": "DictionaryEntry", "key": "LicenseRef-x", "value": f"{BASE}#LicenseRef-x"}])
        # 単独の LicenseRef- は、従来どおりカスタムライセンスを直接指す
        self.assertEqual(self.rels("hasDeclaredLicense")[0]["to"], [f"{BASE}#LicenseRef-x"])

    def test_undefined_licenseref_gets_no_mapping(self):
        self.convert(make_root([P("A", licenseConcluded="MIT AND LicenseRef-nope")]))
        expr = next(n for n in self.by_type("simplelicensing_LicenseExpression")
                    if "LicenseRef-nope" in n["simplelicensing_licenseExpression"])
        self.assertNotIn("simplelicensing_customIdToUri", expr)

    def test_license_list_version(self):
        root = make_root([P("A", licenseConcluded="MIT")], doc_props={"creationInfo": {"licenseListVersion": "3.25"}})
        self.convert(root)
        for e in self.by_type("simplelicensing_LicenseExpression"):
            self.assertEqual(e["simplelicensing_licenseListVersion"], "3.25.0")
        self.assertEqual(ex.normalize_license_list_version("3.25.1"), "3.25.1")
        self.assertIsNone(ex.normalize_license_list_version("v3"))
        rep = self.convert(make_root([P("A")], doc_props={"creationInfo": {"licenseListVersion": "weird"}}))
        self.assertTrue(any("licenseListVersion" in w for w in rep["warnings"]))

    def test_see_also_on_custom_license(self):
        self.convert(make_root([P("A")], licenses=[self.lic_node(seeAlsos=["https://a", "", "https://b"])]))
        cl = self.by_type("expandedlicensing_CustomLicense")[0]
        self.assertEqual(cl["expandedlicensing_seeAlso"], ["https://a", "https://b"])


class DocumentTest(Base):
    def test_comment_on_both_and_unexported_document_properties(self):
        root = make_root([P("A")], extra_sections={"snippets": [{}, {}], "annotations": [{}], "externalDocumentRefs": [{}]})
        rep = self.convert(root, {"comment": "Generation Context: Build"})
        self.assertEqual(self.by_type("software_Sbom")[0]["comment"], "Generation Context: Build")
        self.assertEqual(self.by_type("SpdxDocument")[0]["comment"], "Generation Context: Build")
        self.assertEqual(self.by_type("software_Sbom")[0]["software_sbomType"], ["build"])
        self.assertEqual(rep["unexported_document_properties"],
                         {"snippets": 2, "annotations": 1, "externalDocumentRefs": 1})

    def test_file_nodes_are_still_reported(self):
        root = make_root([P("A")])
        root.children.append(FakeNode("category_folder", children=[FakeNode("file", {"SPDXID": "SPDXRef-F"})]))
        rep = self.convert(root)
        self.assertEqual(rep["unexported_nodes"], {"file": 1})


class IntegrityTest(Base):
    """大きめの SBOM を変換して、出力全体の整合性を確認する（スキーマ検証の代わり）"""

    def test_references_and_vocabulary(self):
        pkgs = [P("A", supplier="Organization: S (s@e.com)", originator="Person: O",
                  licenseConcluded="MIT AND LicenseRef-x", licenseDeclared="LicenseRef-x",
                  checksums=[{"algorithm": "SHA256", "checksumValue": "ab" * 32}],
                  externalRefs=[ExternalRefTest.ref("purl", "pkg:pypi/a@1"), ExternalRefTest.ref("url", "https://x")],
                  releaseDate="2026-01-01T00:00:00Z", primaryPackagePurpose="LIBRARY"),
                P("B"), P("C")]
        rels = [R("SPDXRef-DOCUMENT", "SPDXRef-A", "DESCRIBES"), R("SPDXRef-A", "SPDXRef-B", "DEPENDS_ON"),
                R("SPDXRef-C", "SPDXRef-A", "RUNTIME_DEPENDENCY_OF"), R("SPDXRef-B", "NONE"),
                R("SPDXRef-A", "SPDXRef-Nope"), R("SPDXRef-A", "SPDXRef-C", "WEIRD")]
        root = make_root(pkgs, rels, licenses=[FakeNode("licenses", {"licenseId": "LicenseRef-x", "name": "X",
                                                                       "extractedText": "t"})])
        self.convert(root, {"creators": ["Tool: Extra-1", "Organization: Corp"]})
        ids = {n.get("spdxId") for n in self.graph if "spdxId" in n} | {n["@id"] for n in self.graph if "@id" in n}
        sentinels = {ex.NONE_ELEMENT_IRI, ex.NO_ASSERTION_ELEMENT_IRI, ex.NONE_LICENSE_IRI, ex.NO_ASSERTION_LICENSE_IRI}
        self.assertEqual(len(ids), len([n for n in self.graph if "spdxId" in n or "@id" in n]), "ID の重複")
        for n in self.graph:
            for key in ("from", "creationInfo", "suppliedBy"):
                if key in n:
                    self.assertIn(n[key], ids, (n.get("spdxId"), key))
            for key in ("to", "rootElement", "element", "originatedBy", "createdBy", "createdUsing"):
                for v in n.get(key, []):
                    self.assertTrue(v in ids or v in sentinels, (n.get("spdxId"), key, v))
            if n["type"] in ("Relationship", "LifecycleScopedRelationship"):
                self.assertIn(n["relationshipType"], ex.VALID_RELATIONSHIP_TYPES)
                self.assertGreaterEqual(len(n["to"]), 1)
            if n["type"] == "LifecycleScopedRelationship":
                self.assertIn(n["scope"], ex.VALID_LIFECYCLE_SCOPES)
            for h in n.get("verifiedUsing", []):
                self.assertIn(h["algorithm"], ex.VALID_HASH_ALGORITHMS)
            if "software_primaryPurpose" in n:
                self.assertIn(n["software_primaryPurpose"], ex.VALID_SOFTWARE_PURPOSES)
            if n["type"] == "CreationInfo":
                self.assertGreaterEqual(len(n["createdBy"]), 1)
                self.assertRegex(n["created"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
            # Agent 限定のプロパティに Tool を入れない
            if "suppliedBy" in n:
                target = next(x for x in self.graph if x.get("spdxId") == n["suppliedBy"])
                self.assertNotEqual(target["type"], "Tool")


if __name__ == "__main__":
    unittest.main()
