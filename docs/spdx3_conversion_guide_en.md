# SBOMcraft SPDX 3.0.1 Conversion Guide (Conversion Specification)

This guide describes the feature that converts an SPDX 2.3 SBOM opened in SBOMcraft into SPDX 3.0.1 JSON-LD.
It focuses on **how each SPDX 2.3 field is converted to 3.0.1 (carried over as-is / changes form / filled in / not output)**.

> **This feature is experimental.** Only a subset of fields is supported. Be sure to read [Chapter 5](#5-fields-that-are-not-output) and [Chapter 6](#6-checking-the-conversion-result-report-in-the-log-pane).

---

## Table of Contents

1. [What This Feature Can Do](#1-what-this-feature-can-do)
2. [Procedure](#2-procedure)
3. [Conversion Dialog Fields](#3-conversion-dialog-fields)
4. [Conversion Specification by Field](#4-conversion-specification-by-field)
5. [Fields That Are Not Output](#5-fields-that-are-not-output)
6. [Checking the Conversion Result (Report in the Log Pane)](#6-checking-the-conversion-result-report-in-the-log-pane)
7. [Fields Worth Preparing on the SPDX 2.3 Side Before Conversion](#7-fields-worth-preparing-on-the-spdx-23-side-before-conversion)
8. [Known Limitations and Notes](#8-known-limitations-and-notes)
9. [Post-Conversion Verification (Optional)](#9-post-conversion-verification-optional)
10. [Correspondence with the Official v2.3 → v3.0 Conversion Guide](#10-correspondence-with-the-official-v23--v30-conversion-guide)

### Legend

| Symbol | Meaning |
|---|---|
| ◎ | The value is carried over as-is |
| ○ | The meaning of the value is the same, but the notation or structure changes |
| △ | The original value is missing or unusable, so a different value is supplied (filled in / replaced) |
| × | Not output |

---

## 1. What This Feature Can Do

| Item | Description |
|---|---|
| Input | The SBOM (SPDX 2.3 JSON) currently open in SBOMcraft. **Includes unsaved edits.** |
| Output | An SPDX 3.0.1 JSON-LD file (`.jsonld` / `.json`) |
| Original file | Not modified. The conversion result is saved as a separate file. |
| Target profiles | Core / Software / ExpandedLicensing / SimpleLicensing |
| Basis of conversion rules | The official [v2.3 → v3.0 differences](https://spdx.github.io/using/diff/v2.3-v3.0/) and the 3.0.1 JSON Schema ([Chapter 10](#10-correspondence-with-the-official-v23--v30-conversion-guide)) |

### Basic Policy of the Conversion

- **Values are not filled in arbitrarily.** Names, versions, hashes, purls, etc. that are missing from the original SBOM remain missing in 3.0.1. Missing fields can be detected by CISA / NTIA validation.
  - There are exceptions. See "Fields that are filled in" in [Chapter 7](#7-fields-worth-preparing-on-the-spdx-23-side-before-conversion).
- **The SPDX 2.3 package IDs (`SPDXID`) are carried over.** In 3.0.1 they become IRIs (URL format).
- Fields that have no counterpart in 3.0.1, or that SBOMcraft does not support, are not output. **A summary of what was not output is shown in the log pane.**

---

## 2. Procedure

1. Open an SPDX 2.3 JSON file with **[File] ▸ [Open SBOM JSON]**.
2. Select **[Converter] ▸ [Export to SPDX 3.0 (JSON-LD)]** from the menu.
   - This cannot be selected before an SBOM is loaded.
3. The **conversion dialog** opens. Review and edit the contents, then press **[OK]** ([Chapter 3](#3-conversion-dialog-fields)).
   - Fields shown in red are those whose values could not be determined from the original SBOM.
4. Specify the destination. The default file name is `original_file_name_spdx3.jsonld`.
5. When finished, a completion message appears and **a conversion report is shown in the console pane** ([Chapter 6](#6-checking-the-conversion-result-report-in-the-log-pane)).

---

## 3. Conversion Dialog Fields

SPDX 3.0.1 requires explicit information about who and what created the SBOM, when, and of what kind (the CISA 2026 minimum elements).
The initial values in the dialog are determined from the original SBOM as follows.

| Field | Output location in 3.0.1 | How the initial value is determined | Notes |
|---|---|---|---|
| Document name * | `SpdxDocument.name` / `software_Sbom.name` | `name` in 2.3. `SBOM-Document` if absent | |
| Creator name * | `CreationInfo.createdBy` (Person / Organization) | The **first** `Person:` or `Organization:` entry in `creationInfo.creators` | The remaining original `creators` are also output as creators / tools ([4.1](#41-document-wide-and-ids)) |
| Creator type | Same as above | The prefix above (`Person` / `Organization`). `Organization` if absent | |
| Tool name * | `CreationInfo.createdUsing` (Tool) | The **first** `Tool:` entry in `creators` (prefix removed for display). `SBOMcraft-<version>` if absent | `Tool:` is not needed in the input field |
| Created date/time * | `CreationInfo.created` | `creationInfo.created` in 2.3 | See below |
| SBOM type * | `software_Sbom.software_sbomType` | Determined from `Generation Context: <value>` in the comment | See below |
| Data license | `SpdxDocument.dataLicense` | `dataLicense` in 2.3 (usually `CC0-1.0`) | Choices: `CC0-1.0` / `Apache-2.0` / `MIT` / `NOASSERTION`. If the original value is not in the list, select again |
| Comment | `software_Sbom.comment` | `comment` in 2.3 (or `creationInfo.comment` if absent) | |
| Document ID (display only) | `SpdxDocument.spdxId` | Original `documentNamespace` + `-specv3/document0` | Not editable |

`*` indicates a required field. **[OK] cannot be pressed if the document name, creator name, tool name, or created date/time is empty (or the date/time is invalid). It also cannot be pressed if the creator name is `NOASSERTION` / `NONE`.**

### Creation Date/Time

- It is converted to the 3.0.1 format (UTC, second precision, `YYYY-MM-DDThh:mm:ssZ`). Example: `2026-01-01T09:00:00+09:00` → `2026-01-01T00:00:00Z`. Values without a time zone are treated as UTC.
- If you check **"Use the current date/time (export time)"**, the time at which you press [OK] is used.
- If the original value is missing or cannot be read as a date/time, the box is checked from the start.

### SBOM Type

- The choices are the SPDX 3.0.1 vocabulary: `analyzed` / `build` / `deployed` / `design` / `runtime` / `source`.
- If the 2.3 comment contains something like `Generation Context: Deployed`, `deployed` becomes the initial value (case-insensitive).
- If it cannot be determined from the comment, `analyzed` is entered and **the selection field is highlighted in red**. Confirm the meaning and make a selection (the highlight disappears once you select). Hover over a choice to see the meaning of each value.

### About the Creator

- CISA 2026 requires the creator to be an identifiable Person or Organization.
- **`NOASSERTION` or `NONE` (case-insensitive) cannot be used as the creator name.** The input field turns red, an error message is displayed, and [OK] cannot be pressed. This is because no creator Agent would be created with these values, leaving the `createdBy` (at least one entry), which is mandatory in 3.0.1, empty. Also, if the conversion is invoked without going through the dialog and the creator is empty, the conversion stops with an error rather than writing an invalid file.
- `unknown` triggers a warning, but [OK] can still be pressed. It is output as-is as a creator named `unknown`.

---

## 4. Conversion Specification by Field

### 4.1 Document-Wide and IDs

| SPDX 2.3 | SPDX 3.0.1 | Conversion | Description |
|---|---|---|---|
| Document | Two elements: `SpdxDocument` and `software_Sbom` | ○ | `SpdxDocument` is the document itself; `software_Sbom` is the SBOM itself |
| `spdxVersion` | `CreationInfo.specVersion` = `3.0.1` | △ | Always becomes `3.0.1` |
| `dataLicense` | `SpdxDocument.dataLicense` | ○ | The value selected in the dialog is output as a license expression element |
| `name` | `name` | ◎ | The value from the dialog |
| `comment` | `software_Sbom.comment` and `SpdxDocument.comment` | ◎ | The value from the dialog. Attached to both |
| `creationInfo.created` | `CreationInfo.created` | ○ | Normalized to UTC as described in [Chapter 3](#creation-datetime) |
| `creationInfo.creators` | `createdBy` / `createdUsing` | ○ | The creator and tool from the dialog come first, followed by all original `creators` (`Tool:` goes to `createdUsing`, everything else to `createdBy`). Entries with the same type and name are merged into one |
| `creationInfo.licenseListVersion` | `simplelicensing_licenseListVersion` | ○ | Converted to SemVer (`3.25` → `3.25.0`) and attached to the license expression elements. Values that cannot be made SemVer are not output, and a warning is shown |
| `documentNamespace` | Basis for element IDs | ○ | See below |
| `SPDXID` (`SPDXRef-DOCUMENT`) | ID of `software_Sbom` | ○ | `<base>#SPDXRef-DOCUMENT` |
| `documentDescribes` | `describes` Relationship and root elements | ○ | Only for entries without an equivalent `DESCRIBES` relationship, a `describes` from `SpdxDocument` to the target is created (see "Root elements" below) |
| `externalDocumentRefs` / `snippets` / `annotations` (document level) | — | × | Not output. Counts appear in the log report |

**Base for element IDs**

- The original `documentNamespace` with any trailing `#` or `/` removed and `-specv3` appended becomes the base.
  - Example: `http://spdx.org/spdxdocs/Foo-1234` → base `http://spdx.org/spdxdocs/Foo-1234-specv3`
- A package ID is `<base>#<SPDXID>`, and the document (`SpdxDocument`) ID is `<base>/document0`.
- If the original has no `documentNamespace` (or it does not start with `http(s)://`), the base is built from the document name and a random number. **In this case the IDs change every time you convert.**
- The IDs of newly created elements (Relationships, license expressions, Agents, etc.) are also placed under this base.

**Root elements**

- `software_Sbom.rootElement` contains **the packages that the document `DESCRIBES`**.
  - Packages indicated by any of the following are covered: `DESCRIBES` from `SPDXRef-DOCUMENT`, `DESCRIBED_BY` to `SPDXRef-DOCUMENT`, or `documentDescribes` (multiple packages if multiple are indicated).
  - If none apply, **the first package in the package list** becomes the root and a warning is shown.

### 4.2 Packages (`software_Package`)

Each element in 2.3 `packages` becomes a `software_Package` in 3.0.1 (original order is preserved).

| SPDX 2.3 | SPDX 3.0.1 | Conversion | Description |
|---|---|---|---|
| `SPDXID` | `spdxId` | ○ | `<base>#<SPDXID>`. If `SPDXID` is absent, `<base>#SPDXRef-Package-<sequence number>` |
| `name` | `name` | ◎ | **If absent or empty, it is not output** (not filled in) |
| `versionInfo` | `software_packageVersion` | ◎ | Same as above |
| `supplier` | `suppliedBy` (Agent) | ○ | See [Handling of Agents](#handling-of-agents-organization-person-tool) |
| `originator` | `originatedBy` (Agent) | ○ | Same as above |
| `downloadLocation` | `software_downloadLocation` | ◎ | **Not output** when `NOASSERTION` / `NONE` / empty (3.0.1 cannot express these values) |
| `homepage` | `software_homePage` | ◎ | Same as above |
| `summary` | `summary` | ◎ | Not output if empty |
| `description` | `description` | ◎ | Same as above |
| `sourceInfo` | `software_sourceInfo` | ◎ | Same as above |
| `comment` | `comment` | ◎ | Same as above |
| `attributionTexts` | `software_attributionText` | ◎ | Empty elements are removed |
| `releaseDate` / `builtDate` / `validUntilDate` | `releaseTime` / `builtTime` / `validUntilTime` | ○ | Converted to UTC `YYYY-MM-DDThh:mm:ssZ`. Unreadable values are not output and a warning is shown |
| `primaryPackagePurpose` | `software_primaryPurpose` | ○ | Converted, e.g. `LIBRARY` → `library`, `OPERATING-SYSTEM` → `operatingSystem`. Values not in the vocabulary are not output and a warning is shown |
| `copyrightText` | `software_copyrightText` | ◎／△ | Used as-is if present. **If absent or empty, `NOASSERTION` is entered** |
| `checksums` | `verifiedUsing` (Hash) | ○ | See [Hashes](#hashes) |
| `packageVerificationCode` | `verifiedUsing` (PackageVerificationCode) | ○ | Algorithm is `sha1`. Excluded files are also carried over |
| `externalRefs` | `software_packageUrl` / `externalIdentifier` / `software_contentIdentifier` / `externalRef` | ○ | See [External References](#external-references-externalrefs) |
| `licenseDeclared` / `licenseConcluded` / `licenseComments` | Relationship | ○ | See [4.3 Licenses](#43-licenses) |
| All other fields | — | × | See [Chapter 5](#5-fields-that-are-not-output) |

#### Handling of Agents (Organization, Person, Tool)

The strings in `supplier` / `originator` / creators are interpreted in the form `type: name` and become **Agent elements**.

| 2.3 value | 3.0.1 |
|---|---|
| `Organization: Example Corp` | `Organization` (name `Example Corp`) |
| `Person: Taro Yamada (taro@example.com)` | `Person` (name `Taro Yamada`). The email address becomes the `externalIdentifier` (`email`) of that Agent. The `<taro@example.com>` format is handled the same way |
| `Tool: foo-1.0` | `Tool` (name `foo-1.0`). If written in `supplier` / `originator`, it becomes a `SoftwareAgent` (because `suppliedBy` / `originatedBy` are restricted to Agents) and a warning is shown |
| `NOASSERTION` / `NONE` / `Organization: NOASSERTION`, etc. | **No Agent is created** (`suppliedBy` / `originatedBy` are not output) |
| No prefix, or a prefix other than `Person` / `Organization` / `Tool` (`Foo Corp`, `Foo: bar`, etc.) | `Agent` (name is the entire string). It is not assumed to be an `Organization` |

- Agents with the same type, name (and email) are merged into a single element.

#### Hashes

Each element of 2.3 `checksums` becomes a 3.0.1 `Hash` (`algorithm` and `hashValue`).

- Algorithm names change to the 3.0.1 notation (case, `-`, and `_` are ignored).

| 2.3 `algorithm` | 3.0.1 `algorithm` |
|---|---|
| `SHA1` / `SHA224` / `SHA256` / `SHA384` / `SHA512` | `sha1` / `sha224` / `sha256` / `sha384` / `sha512` |
| `SHA3-224` / `SHA3-256` / `SHA3-384` / `SHA3-512` | `sha3_224` / `sha3_256` / `sha3_384` / `sha3_512` |
| `BLAKE2b-256` / `BLAKE2b-384` / `BLAKE2b-512` | `blake2b256` / `blake2b384` / `blake2b512` |
| `BLAKE3` | `blake3` |
| `MD2` / `MD4` / `MD5` / `MD6` | `md2` / `md4` / `md5` / `md6` |
| `ADLER32` | `adler32` |
| Any other name | `other` |
| **Empty algorithm** | `other` (the original is not misrepresented as `sha256` etc. **A warning is shown**) |

- Elements whose `checksumValue` is `NOASSERTION` / `NONE` / empty are not output.
- If no hashes remain, `verifiedUsing` itself is not output (no dummy is inserted).

#### External References (externalRefs)

| 2.3 external reference | 3.0.1 | Conversion |
|---|---|---|
| `purl` (or `referenceLocator` starts with `pkg:`), only one in the package, and no `comment` | `software_packageUrl` | ○ |
| `purl`, with two or more, or with a `comment` | `externalIdentifier` (`packageUrl`). `comment` is also carried over | ○ |
| `cpe23Type` (or starts with `cpe:2.3:`) | `externalIdentifier` (`cpe23`) | ○ |
| `cpe22Type` (or starts with `cpe:/`) | `externalIdentifier` (`cpe22`) | ○ |
| `swid` | `externalIdentifier` (`swid`) | ○ |
| `gitoid` | `software_contentIdentifier` (`gitoid`) | ○ |
| `swh` | `software_contentIdentifier` (`swhid`) | ○ |
| `url` | `externalRef` (`securityOther`) | ○ |
| `advisory` / `fix` | `externalRef` (`securityAdvisory` / `securityFix`) | ○ |
| `maven-central` / `npm` / `nuget` / `bower` | `externalRef` (`mavenCentral` / `npm` / `nuget` / `bower`) | ○ |
| Any other `referenceType` | `externalRef`. `securityOther` if `referenceCategory` is `SECURITY`, otherwise `other`. The original type name is kept in `comment` as `Original referenceType: …` | △ |

- `externalRef` carries over `locator` (the value of `referenceLocator`) and `comment`.
- `referenceCategory` is not output (3.0.1 expresses it through the type; it is referenced only when converting `SECURITY` to `securityOther` above).
- External references whose `referenceLocator` is empty are not output (counted in the report as `(no locator)`).
- Even if the 2.3 external references contain no purl, if the package has a `packageUrl` / `purl` key whose value starts with `pkg:`, that value is used.

### 4.3 Licenses

In 2.3 these were the `licenseDeclared` / `licenseConcluded` properties of a package, but 3.0.1 expresses them with **Relationships linking the package and the license**.

| 2.3 | 3.0.1 |
|---|---|
| `licenseDeclared` | `hasDeclaredLicense` Relationship |
| `licenseConcluded` | `hasConcludedLicense` Relationship |

**These two Relationships are always created for each package** (even if the original fields are absent). The target of each Relationship depends on the original value as follows.

| 2.3 value | Relationship target (`to`) | Conversion |
|---|---|---|
| `MIT`, `Apache-2.0 OR MIT`, `GPL-2.0-only WITH Classpath-exception-2.0`, etc. | A license expression element (`simplelicensing_LicenseExpression`). The expression string is entered **as-is** | ○ |
| `LicenseRef-xxx` (defined in `hasExtractedLicensingInfos`) | The corresponding custom license element ([4.5](#45-extracted-licensing-info-hasextractedlicensinginfos)) | ○ |
| `NOASSERTION` | The fixed IRI that means "no assertion" (`…/ExpandedLicensing/NoAssertionLicense`) | ○ |
| `NONE` | The fixed IRI that means "none" (`…/ExpandedLicensing/NoneLicense`) | ○ |
| **Field absent or empty** | Same as `NOASSERTION` | △ |
| An IRI starting with `http` | That IRI is referenced as-is | ◎ |

- **The same license expression is merged into a single element** (one element per expression).
- Expression strings are neither validated nor normalized (matching against the SPDX License List can be done with SBOMcraft's "License Check").
- **When an expression contains `LicenseRef-`** (e.g. `MIT AND LicenseRef-x`), if that `LicenseRef-x` is a custom license in the document, it is linked to its IRI through `simplelicensing_customIdToUri` of the license expression element. A `LicenseRef-` with no definition is simply left in the expression string.
- `licenseComments` goes into the `comment` of the `hasConcludedLicense` Relationship (because it is a comment on the conclusion).
- `licenseInfoFromFiles` is not output (removed in 3.0).

### 4.4 Relationships

Each element of 2.3 `relationships` becomes a 3.0.1 `Relationship`.

| 2.3 | 3.0.1 | Conversion |
|---|---|---|
| `spdxElementId` | `from` | ○ (ID becomes an IRI) |
| `relatedSpdxElement` | `to` (array of one) | ○ |
| `relationshipType` | `relationshipType` (and `scope` if needed) | ○ (table below) |
| `comment` | `comment` | ◎ |

- A relationship whose source or target cannot be resolved to an output element (a package or the document itself) — for example a file or a nonexistent ID — is **not output, and a warning is shown.**
- `SPDXRef-DOCUMENT` in 2.3 points to the `software_Sbom`.
- **A relationship whose `relatedSpdxElement` is `NONE` / `NOASSERTION`** gets `completeness` (`NONE` → `complete`, `NOASSERTION` → `noAssertion`), and the 3.0.1 reserved individual (`NoneElement` / `NoAssertionElement`) is put in `to`. If the type requires swapping direction ("Swap" in the table below), it is not output and a warning is shown.
  - This conversion has been confirmed to pass both `check-jsonschema` and `spdx3-validate` ([Chapter 9](#9-post-conversion-verification-optional)). If you do not want it to be output, set `EMIT_NONE_ASSERTION_RELATIONSHIPS` in `core/spdx3_exporter.py` to `False`.

**Relationship type conversion** (the official mapping table)

"Swap" means `from` and `to` are exchanged. Types with a "Scope" become a `LifecycleScopedRelationship` with a `scope` attached.

| 2.3 | 3.0.1 | Swap | Scope |
|---|---|---|---|
| `DEPENDS_ON` | `dependsOn` | | |
| `DEPENDENCY_OF` | `dependsOn` | ○ | |
| `BUILD_DEPENDENCY_OF` | `dependsOn` | ○ | `build` |
| `DEV_DEPENDENCY_OF` | `dependsOn` | ○ | `development` |
| `RUNTIME_DEPENDENCY_OF` | `dependsOn` | ○ | `runtime` |
| `TEST_DEPENDENCY_OF` | `dependsOn` | ○ | `test` |
| `OPTIONAL_DEPENDENCY_OF` | `hasOptionalDependency` | ○ | |
| `PROVIDED_DEPENDENCY_OF` | `hasProvidedDependency` | ○ | |
| `BUILD_TOOL_OF` / `DEV_TOOL_OF` / `TEST_TOOL_OF` | `usesTool` | ○ | `build` / `development` / `test` |
| `DESCRIBES` | `describes` | | |
| `DESCRIBED_BY` | `describes` | ○ | |
| `CONTAINS` | `contains` | | |
| `CONTAINED_BY` | `contains` | ○ | |
| `GENERATES` | `generates` | | |
| `GENERATED_FROM` | `generates` | ○ | |
| `ANCESTOR_OF` / `DESCENDANT_OF` | `ancestorOf` / `descendantOf` | | |
| `VARIANT_OF` | `hasVariant` | ○ | |
| `COPY_OF` | `copiedTo` | ○ | |
| `AMENDS` | `amendedBy` | ○ | |
| `PATCH_FOR` / `PATCH_APPLIED` | `patchedBy` | ○ | |
| `PACKAGE_OF` | `packagedBy` | ○ | |
| `STATIC_LINK` / `DYNAMIC_LINK` | `hasStaticLink` / `hasDynamicLink` | | |
| `HAS_PREREQUISITE` | `hasPrerequisite` | | |
| `PREREQUISITE_FOR` | `hasPrerequisite` | ○ | |
| `DISTRIBUTION_ARTIFACT` | `hasDistributionArtifact` | | |
| `EXPANDED_FROM_ARCHIVE` | `expandsTo` | ○ | |
| `FILE_ADDED` / `FILE_DELETED` / `FILE_MODIFIED` | `hasAddedFile` / `hasDeletedFile` / `modifiedBy` | ○ | |
| `DATA_FILE_OF` | `hasDataFile` | ○ | |
| `TEST_OF` / `TEST_CASE_OF` | `hasTest` / `hasTestCase` | ○ | |
| `EXAMPLE_OF` | `hasExample` | ○ | |
| `DOCUMENTATION_OF` | `hasDocumentation` | ○ | |
| `SPECIFICATION_FOR` | `hasSpecification` | ○ | |
| `REQUIREMENT_DESCRIPTION_FOR` | `hasRequirement` | ○ | |
| `METAFILE_OF` | `hasMetadata` | ○ | |
| `DEPENDENCY_MANIFEST_OF` | `hasDependencyManifest` | ○ | |
| `OPTIONAL_COMPONENT_OF` | `hasOptionalComponent` | ○ | |
| `OTHER` | `other` | | |

- Types already written in the 3.0.1 notation (such as `dependsOn`) are used as-is.
- **Types not listed above become `other`.** The original type name is kept in `comment` as `Original relationshipType: <original name>`, and a warning appears in the log pane.
- 2.3 `documentDescribes` is treated as having the same meaning as a `DESCRIBES` relationship ([4.1](#41-document-wide-and-ids)).

### 4.5 Extracted Licensing Info (hasExtractedLicensingInfos)

Each element of 2.3 `hasExtractedLicensingInfos` becomes a 3.0.1 `expandedlicensing_CustomLicense`.

| 2.3 | 3.0.1 | Conversion |
|---|---|---|
| `licenseId` (`LicenseRef-xxx`) | `spdxId` (`<base>#LicenseRef-xxx`) | ○ |
| `name` | `name` (`Custom License` if absent) | ◎／△ |
| `extractedText` | `simplelicensing_licenseText` (empty string if absent) | ◎ |
| `comment` | `comment` | ◎ |
| `seeAlsos` | `expandedlicensing_seeAlso` | ◎ |

### 4.6 Files, Snippets, Annotations

| SPDX 2.3 | Result |
|---|---|
| `files` (file information) | **Not output.** The log shows "Nodes not written to 3.0.1: file×count" |
| `snippets` / `annotations` / `externalDocumentRefs` (document level) | Not output. Counts appear in the log report |

---

## 5. Fields That Are Not Output

### 5.1 Package Fields

The following fields are not output to 3.0.1 even if they have values. The log pane shows the field names and counts (fields with empty values are not counted).

| Field | Notes |
|---|---|
| `filesAnalyzed` | Removed in 3.0 (no corresponding property) |
| `packageFileName` | Per the official rules it is expressed with File and `hasDistributionArtifact`, but File is unsupported, so it is not output |
| `licenseInfoFromFiles` | Removed in 3.0 (the official recommendation is to record it with an Annotation, but Annotation is unsupported) |
| `hasFiles` | File unsupported |
| `annotations` | Annotation unsupported |
| Other fields (custom keys, etc.) | |

### 5.2 Document Fields and Nodes

| Field | Notes |
|---|---|
| `files` (file information) | File unsupported. The log shows "Nodes not written to 3.0.1: file×count" |
| `snippets` / `annotations` / `externalDocumentRefs` (document level) | Unsupported. The log shows counts as "Document-level items not written to 3.0.1" |

### 5.3 Items Where Only Part Is Not Output (Not Shown in the Log)

- `referenceCategory` of external references ([4.2](#external-references-externalrefs))
- The original relationship when a relationship was not output (a warning is shown)

---

## 6. Checking the Conversion Result (Report in the Log Pane)

When the conversion finishes, the console pane at the bottom of the screen shows the following.

| Display | Content |
|---|---|
| `Converted to SPDX 3.0.1: Package N / Relationship N / license relationships N / custom licenses N / Agent N` | Counts of output elements. "License relationships" is the total of `hasDeclaredLicense` and `hasConcludedLicense` (number of packages × 2) |
| `Document ID: …` | The ID of the output document (`SpdxDocument`) |
| `Package properties not written to 3.0.1: field×count, …` | The fields in [5.1](#51-package-fields) (top 5 by count; the rest as "and N more") |
| `externalRefs types not written to 3.0.1: type×count, …` | External references other than purl and CPE |
| `Nodes not written to 3.0.1: file×count` | File information, etc. |
| `Document-level items not written to 3.0.1: snippets×count, …` | Document-level `snippets` / `annotations` / `externalDocumentRefs` |
| `N warning(s) during conversion:` | Cases such as: a relationship type converted to `other`; a relationship not output because its source/target is not among the output elements; an empty hash algorithm converted to `other`; a date or purpose that could not be converted; `Tool:` written in `supplier`; the first package used as the root element (up to 10 shown; the rest as "and N more") |

Lines for "not written…" are not shown if nothing applies.

---

## 7. Fields Worth Preparing on the SPDX 2.3 Side Before Conversion

These are fields related to the CISA 2026 minimum elements. **If the original SBOM has no value, it also stays absent in 3.0.1** (running CISA2026 under SBOMcraft's Validation first lets you check for gaps).

| Field | Where to check in 2.3 | Conversion result if absent |
|---|---|---|
| Component name | `name` | `name` is not output |
| Version | `versionInfo` | `software_packageVersion` is not output |
| Supplier | `supplier` (or `originator`) | `suppliedBy` / `originatedBy` are not output. Same for `NOASSERTION` |
| Identifier | purl or CPE in `externalRefs` | `software_packageUrl` / `externalIdentifier` are not output |
| Hash | `checksums` (each element's `algorithm` is also required) | `verifiedUsing` is not output. Elements with an empty `algorithm` produce an error in Validation (CISA2026) |
| License | `licenseDeclared` / `licenseConcluded` | A `NOASSERTION` license relationship is created |
| Dependencies | `relationships` (`DEPENDS_ON`, etc.) | No Relationship is output |
| Root element | `DESCRIBES` from `SPDXRef-DOCUMENT`, or `documentDescribes` | The first package becomes the root (a warning is shown) |
| Creator | `Person:` / `Organization:` in `creationInfo.creators` | Must be entered in the dialog (cannot press [OK] without it) |
| Generation tool | `Tool:` in `creationInfo.creators` | Must be entered in the dialog (default is `SBOMcraft-<version>`) |
| Created date/time | `creationInfo.created` | The dialog defaults to the current date/time |
| Generation phase | `Generation Context: Deployed`, etc. in the comment | SBOM type is highlighted in red and must be selected |

### Fields That Are Filled In or Replaced (Summary)

| Situation | Value entered |
|---|---|
| `copyrightText` absent or empty | `NOASSERTION` |
| `licenseDeclared` / `licenseConcluded` absent or empty | `NOASSERTION` license relationship |
| Hash `algorithm` empty | `other` (a warning is shown) |
| Creation date/time absent or unreadable | Current date/time (export time) |
| Relationship type not in the mapping table | `other` (original name kept in `comment`) |
| No relationship indicating the root element | The first package (a warning is shown) |
| External reference with unknown `referenceType` | `externalRef` (`securityOther` or `other`; original name kept in `comment`) |
| `spdxVersion` | `3.0.1` |

---

## 8. Known Limitations and Notes

- **This is an experimental feature.** Before importing or validating the conversion result with other tools, we recommend the checks in [Chapter 9](#9-post-conversion-verification-optional).
- **Relationships pointing to files are not output.** Because file information is not output, relationships such as `CONTAINS` that point to files are omitted with a warning (outputting a relationship that references a nonexistent element would fail SHACL validation). Note that SBOMs that use files will end up with fewer relationships.
- **Relationships whose source is `NOASSERTION` / `NONE` / a nonexistent ID**, and **relationships whose target is a nonexistent ID**, are also not output (a warning is shown). Relationships whose target is `NONE` / `NOASSERTION` are expressed with `completeness` ([4.4](#44-relationships)).
- The **root element** is the package indicated by `DESCRIBES` / `documentDescribes`, or the first package if none ([4.1](#41-document-wide-and-ids)).
- **When `downloadLocation` / `homepage` is `NOASSERTION` / `NONE`**, it is not output. The official SPDX online tools may output these as strings.
- **File, Annotation, Snippet, and `externalDocumentRefs`** are unsupported.
- If the original has no `documentNamespace`, **the IDs change on every conversion**. Keep this in mind when comparing conversion results of the same SBOM.
- The conversion target is **the current in-memory content (including unsaved edits)**. It may differ from the original file.
- The conversion result cannot be loaded by SBOMcraft (input is SPDX 2.3 only).

---

## 9. Post-Conversion Verification (Optional)

You can check the output file with the JSON Schema and the official SPDX validator.

```
check-jsonschema --verbose --schemafile spdx-json-schema.json <output file>
spdx3-validate --json <output file>
```

- `spdx-json-schema.json` is the SPDX 3.0.1 JSON Schema (found in `spdx_models/v3.0.1/` of the repository).
- `check-jsonschema` can be installed with `pip install check-jsonschema`. For how to obtain `spdx3-validate`, see the SPDX project page.
- If these tools report issues, check whether they correspond to the limitations in [Chapter 8](#8-known-limitations-and-notes).

### Verification Record

Eight minimal samples (license NOASSERTION / NONE, missing supplier, missing name / version / hash / purl, external references, relationship types, files, no documentNamespace, LicenseRef-) were converted and confirmed to pass both `check-jsonschema` 0.40.0 and `spdx3-validate` 0.0.7 (2026-12-06). The sample with creator `NOASSERTION` makes the conversion stop with an error before writing. This is the result within the scope checked and does not guarantee conformance for all SBOMs.

### Post-Revision Verification (2026-12-10)

After the revision aligning the conversion with the official conversion rules (relationship type mapping table, external references, dates / purpose, Agents, root elements, relationships with `NONE` / `NOASSERTION`, `customIdToUri`, etc.), the conversion results of the following two samples were validated with both `check-jsonschema` and `spdx3-validate`, and were confirmed to pass without errors.

| Sample | Content |
|---|---|
| Real SBOM (SBOM of SBOMcraft 0.7.8.0) | 17 packages, 20 relationships, 1 extracted license |
| Synthetic sample | Relationship swapping and scope, relationships targeting `NONE` / `NOASSERTION`, unknown relationship type (`other`), Agent with email, Agent of unknown type, `Tool:` in `supplier` (`SoftwareAgent`), multiple purl / cpe23 / swid / gitoid / advisory / unknown `referenceType`, `packageVerificationCode`, dates / purpose, compound license expression containing `LicenseRef-` (`customIdToUri`), `licenseListVersion`, `licenseComments`, `documentDescribes`, multiple `creators` |

This too is the result within the scope checked and does not guarantee conformance for all SBOMs. Inputs not included in the samples above (for example, swap types other than the `DEPENDENCY_OF` family, relationships pointing to files) have only had vocabulary and reference consistency confirmed by unit tests.

---

## 10. Correspondence with the Official v2.3 → v3.0 Conversion Guide

Support status for the conversion rules described on the [official differences page](https://spdx.github.io/using/diff/v2.3-v3.0/).

| Official conversion | Status |
|---|---|
| Relationship type mapping table (swapping, LifecycleScope) | Supported ([4.4](#44-relationships)) |
| Relationships targeting `NONE` / `NOASSERTION` (`completeness`) | Supported |
| Agent: decomposition into Person / Organization / Tool, email as `externalIdentifier` | Supported |
| Agent: unknown types become `Agent` | Supported |
| ExternalIdentifier: cpe22 / cpe23 / swid / packageUrl | Supported |
| ContentIdentifier: gitoid / swhid | Supported |
| ExternalRef: other external references, `url` → `securityOther` | Supported |
| packageUrl: only a single purl without `comment` | Supported |
| Dates: `releaseDate` / `builtDate` / `validUntilDate` | Supported |
| `primaryPackagePurpose` → `software_primaryPurpose` | Supported |
| SemVer conversion of `licenseListVersion` | Supported |
| ExtractedLicenseInfo → CustomLicense (including `seeAlsos`) | Supported |
| `checksums` → `verifiedUsing` (Hash), `packageVerificationCode` | Supported |
| Removal of `filesAnalyzed` and `licenseInfoFromFiles` | As per the official rules (not output) |
| Annotation (independent element with `subject`) | **Unsupported** |
| File (`FileType` → `contentType` / `softwarePurpose`, `fileContributor`, relationships pointing to files) | **Unsupported** |
| Snippet | **Unsupported** |
| `packageFileName` → File and `hasDistributionArtifact` | **Unsupported** |
| `externalDocumentRefs` → NamespaceMap / ExternalMap | **Unsupported** |
