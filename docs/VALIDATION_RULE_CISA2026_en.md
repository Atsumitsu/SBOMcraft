# 📋 SBOM Conformance Validation Rules: Technical Specification (NTIA / CISA 2026 Compliant)

This document is a technical specification that defines the decision logic of the automated conformance validation engine for the **NTIA Minimum Elements** and the **CISA 2026 Extended Minimum Elements (compliant with the 2026 Minimum Elements for an SBOM)** implemented in this system (SBOMcraft), the rules for handling unspecified data values (`NOASSERTION` / `unknown`, etc.), and the error handling.

---

## 1. Definition of Validation Profiles (Standards)

The system provides the following validation profiles (policy settings) according to the purpose of validation.

| Profile | Compliant standard / baseline | Main validation targets / scope |
| --- | --- | --- |
| **NTIA** | NTIA Minimum Elements for an SBOM | The minimum mandatory metadata for identifying components (name, version, provider identification, etc.). |
| **CISA 2026** | **2026 Minimum Elements for an SBOM** (joint CISA / international partner guidelines) | In addition to the NTIA requirements: creator digital signature, generation tool version information, generation context, hash values and license information, and coverage of the nested dependency graph. |

---

## 2. Validation Rules and Decision Criteria

The validation engine applies static analysis rules to the root element of the SPDX document and to all package elements it contains (the `packages` array).

### 2.1. Requirements Common to NTIA / CISA 2026 (Per Package)

The following items are mandatory (decision category: **Error**) for every package element regardless of the selected profile. If even one deficiency is detected, the conformance result for the entire SBOM is **"Failed"**.

* **Component Name (Name)**

* **Decision category**: Error

* **Logic**: The `name` key does not exist in the package object, or its value is an empty string (`""`).

* **Error code / message**: `ERR_NTIA_NAME_MISSING` / Name missing

* **Version Information (Version)**

* **Decision category**: Error

* **Logic**: The `versionInfo` key does not exist in the package object, or its value is an empty string (`""`).

* **Error code / message**: `ERR_NTIA_VERSION_MISSING` / Version missing

* **Creator / Provider (Supplier / Producer)**

* **Decision category**: Error

* **Logic**: In both the `supplier` and `originator` fields, the value does not exist or is a value indicating unspecified (`NOASSERTION` / `Organization: unknown`, etc.).

* **Specification note**: Identifying the origin (provenance) of software is fundamental to supply chain security, so this is handled strictly as an Error.

* **Error code / message**: `ERR_NTIA_PROVIDER_MISSING` / Identifier (Supplier/Originator) missing

---

### 2.2. Additional CISA 2026 Extended Requirements

When **CISA 2026** is specified as the profile, the following metadata and structural validations are executed in addition to 2.1 above. Items newly added or extended in the 2026 revision are included in the validation.

#### A. Document-Level (Metadata) Validation Items

| Requirement | Decision category | Decision condition / detailed logic | Error code / on-screen message |
| --- | --- | --- | --- |
| **A. SBOM Author (Author)**<br> | **Error**<br> | The `creationInfo.creators` array contains no identifier string beginning with `Person:` or `Organization:` (or only `unknown` is specified). | `ERR_CISA_AUTHOR_MISSING`<br><br>A. The SBOM author (Author) is not specified. |
| **I. Generation Tool Name (Tool Name)**<br> | **Error**<br> | The `creationInfo.creators` array contains no identifier string beginning with `Tool:`. | `ERR_CISA_TOOL_MISSING`<br><br>I. The generation tool name (Tool Name) is not specified. |
| **I-2. Generation Tool Version (Tool Version)**<br> | **Warning** | The `Tool:` string in `creationInfo.creators` contains no version number (digits, hyphens, slashes, etc.). | `WRN_CISA_TOOL_VERSION_MISSING`<br><br>I. The generation tool version (Tool Version) may not be stated. |
| **J. Timestamp (Timestamp)**<br> | **Error**<br> | The `creationInfo.created` field does not exist or cannot be parsed as ISO 8601. | `ERR_CISA_TIMESTAMP_MISSING`<br><br>J. The timestamp (Timestamp) is not specified. |
| **K. Generation Context (Generation Context)**<br> | **Warning**<br> | The `comment` field of the document root or `creationInfo` contains no keyword indicating the generation phase, such as `before build` / `build` / `after build`. | `WRN_CISA_CONTEXT_MISSING`<br><br>K. Stating the SBOM generation context (Generation Context) is recommended. |
| **H. Dependency Coverage (Relationships Coverage)**<br> | **Error**<br> | The number of entries in the `relationships` array directly under the document root is **0**. | `ERR_CISA_RELATION_EMPTY`<br><br>H. The dependency graph (Relationships) contains no entries. |

#### B. Package-Level and Context Structure Validation Items

| Requirement | Decision category | Decision condition / detailed logic | Error code / on-screen message |
| --- | --- | --- | --- |
| **E. Software Identifiers (Identifiers)**<br> | **Warning**<br> | The `externalRefs` of each package are scanned, and no `referenceType` of `purl`, `cpe22Type`, or `cpe23Type` is defined. | `WRN_CISA_IDENTIFIER_MISSING`<br><br>Identifier (purl/CPE) missing |
| **F. Hash Values and Algorithm (Hashes & Algorithm)**<br> | **Warning**<br> | The `checksums` array does not exist or is empty, or the hash value / result in an element is `NOASSERTION` / `NONE`. Considering the effect of meta-packages and the like, this is judged as a **Warning (conformance passes)**. | `WRN_CISA_HASH_MISSING`<br><br>Hash / algorithm not stated |
| **F-2. Hash Algorithm (Hash Algorithm)**<br> | **Error**<br> | An element of `checksums` has an `algorithm` that does not exist, is empty, or is `NOASSERTION` / `NONE` / `unknown`. `algorithm` is a required field in SPDX 2.3 and its absence is an error in the SBOM, so it is judged as an **Error**. An element whose algorithm is unknown is not counted as a valid hash (therefore `WRN_CISA_HASH_MISSING` and `ERR_CISA_WEAK_HASH_ALGORITHM` are not reported in addition). | `ERR_CISA_HASH_ALGORITHM_MISSING`<br><br>The hash algorithm (algorithm) is not specified. |
| **G. License Information (License)**<br> | **Warning**<br> | Both `licenseConcluded` and `licenseDeclared` are `NOASSERTION` / `NONE` / absent. Judged as a **Warning (conformance passes)**. | `WRN_CISA_LICENSE_MISSING`<br><br>License not stated (NOASSERTION) |

---

## 3. Rules for Handling Undefined / Reserved Values (`NOASSERTION`, `NONE`, `unknown`)

In CISA 2026 practice, there are cases where information cannot be determined because of the limits of the generating tool or constraints of the source code. To balance the suppression of false positives in practice with strict security management, this system defines the handling of undefined and reserved values based on the following principles.

### 3.1. List of Defined (Reserved) Words and Notations Covered

* **`NOASSERTION`**: A state defined by the SPDX standard in which "the creator tried to confirm or determine the information but does not specify it, or has explicitly deferred confirmation."

* **`NONE`**: A state defined by the SPDX standard in which "it has been confirmed that the relevant element or data is not presented or does not exist."
* **`unknown` / `UNKNOWN`**: A string indicating that "the provider (Producer/Supplier) or creator is unknown" (case-insensitive).

### 3.2. Decision Matrix by Field

| Field | Decision value (value of the key) | Decision category | Rationale / operating policy |
| --- | --- | --- | --- |
| **Supplier / Producer**<br> | `NOASSERTION`<br><br>`Organization: unknown`<br><br>`Person: unknown`<br><br>`NONE` | **Non-conformant (Error)**<br> | Identifying the provider and developing organization of a component is an absolute prerequisite for supply chain vulnerability response (VEX integration, etc.), so no unspecified notation is tolerated. |
| **Author (document creator)**<br> | `Organization: unknown`<br><br>`Person: unknown` | **Non-conformant (Error)**<br> | It violates the rule that clarifies who is responsible for creating the SBOM itself, and is therefore non-conformant. |
| **Cryptographic Hash**<br> | `NOASSERTION`<br><br>`NONE` | **Warning (Warning)**<br> | Considering structural reasons why an executable binary hash cannot be calculated, such as source code packages and virtual meta-packages, the conformance decision itself passes (Warning). |
| **License**<br> | `NOASSERTION`<br><br>`NONE` | **Warning (Warning)**<br> | Considering cases where licenses are undefined in in-house code and leaf libraries of the dependency tree, this is recorded and presented as a warning. |
| **Generation Context**<br> | Not stated | **Warning (Warning)**<br> | Although stating it in the comment field is standardized in SPDX 2.3 and similar versions, the data format is not unified, so it is treated as a warning. |
