# SBOMcraft

 [English](readme.md) | [日本語](readme_ja.md)

SBOMcraft is a lightweight Windows desktop application for viewing, editing, validating, comparing, and converting Software Bill of Materials (SBOM) documents.

It supports SPDX 2.3 JSON import/export and provides experimental SPDX 3.0.1 JSON-LD generation. SBOMcraft also includes validation features based on NTIA minimum elements and CISA's 2026 minimum SBOM requirements.

## Features

- Fast SPDX 2.3 JSON parsing and visualization
- Tree view of relationships and drag-and-drop editing
- SPDX 2.3 JSON editing
- Experimental SPDX 3.0.1 JSON-LD export
- NTIA minimum elements validation
- CISA 2026 minimum requirements validation
- SPDX license verification
- Excel integration for bulk editing
- SBOM comparison and change analysis
- Drag & Drop support
- Japanese and English user interface

## Multi-language Support

SBOMcraft supports both Japanese and English user interfaces.

The display language is automatically selected based on the Windows display language. You can also change it manually via the "Language" option in the File menu (changes will take effect after a restart).

## Supported Formats

### Input

- SPDX 2.3 JSON

### Output

- SPDX 2.3 JSON
- SPDX 3.0.1 JSON-LD (experimental)

## Main Functions

### Fast and Responsive SBOM Loading

- Uses QThread-based background processing to keep the UI responsive while loading large SPDX documents.
- Parsing progress is displayed in real time in the log panel.

### Hierarchical Tree View and JSON Viewer

- Browse SBOM structures using an intuitive tree view.
- View component details and the corresponding JSON source side by side.

### NTIA / CISA Validation

- Validate SBOM documents against NTIA minimum elements.
- Validate against CISA 2026 minimum SBOM requirements.
- Highlight validation issues directly in the tree view.
- Designed to perform efficiently even with large SBOM files.
- Automatically generate detailed validation reports.
- For cases with more than 100 findings, an HTML file is generated and displayed in a browser.

> **Note**
>
> The validation engine is an independent implementation provided by SBOMcraft and is not an official CISA validation tool.
>
> For validation details, see `VALIDATION_RULE_CISA2026.md`.

### SPDX 3.0.1 JSON-LD Conversion

- A feature for converting from SPDX 2.3 JSON to SPDX 3.0.1 JSON-LD is provided.
- This is currently an experimental feature and supports only a subset of fields.
- Files, annotations, snippets, and `externalDocumentRefs` are not supported.
- For further details, please refer to `spdx3_conversion_guide.md`.
- For details, see spdx3_conversion_guide.md.

### License Verification

- Retrieve SPDX License information.
- Check license identifiers used in the SBOM against SPDX License List definitions.
- Export validation results to CSV format.
- An internet connection is required to retrieve the SPDX License List (it is fetched from spdx.org).

### SBOM Editing

- Edit package information directly from the GUI.
- Save modifications back to the SBOM document.
- Export package information to Excel.
- Import modified Excel files back into the SBOM.

For details, see `excel_integration_guide.md`.

### Editing Relationships (PoC)

- Relationships are displayed in a parent-to-child tree structure based on packages, and can be reassigned via drag-and-drop.
- Drag an item to move it; hold the Ctrl key while dragging to copy it. If an item cannot be dropped in a specific location, it will be highlighted with a red border, accompanied by an explanation.
- Packages that are not part of any relationship are grouped under "Unrelated (Isolated)"; you can drag items from this group to establish new dependencies.
- Operations that would create a circular dependency are disallowed. If a circular dependency already exists within an SBOM, it will not be expanded infinitely; instead, it is marked with a 🔁 symbol, allowing you to identify and remove it.
- Changes are not applied to the SBOM until you click "Apply." Undo and redo functions are supported.
- You can toggle the relationship types displayed (the default is `DEPENDS_ON`). Relationships that are not currently displayed remain unchanged.
- These operations apply specifically to relationships between packages. Relationships involving Files, ExtractedLicenses, or `SPDXRef-DOCUMENT` are preserved as-is.

### SBOM Comparison

- Compare the currently opened SBOM with another SBOM file.
- Compare the original file with the currently edited content.
- Detect additions, removals, version changes, and other modifications.
- Multiple matching methods are available:
  - Automatic (purl → name)
  - SPDXID
  - Name + Version
  - Name Only
  - purl Only
- Highlight potentially important changes such as checksum mismatches.
- Export comparison results to CSV.
- Apply the values from the selected rows in side B to the current SBOM.

### Drag & Drop Support

- Open SBOM files by dragging them into the application window.
- Dropping two files simultaneously automatically starts a comparison.
- More than two files dropped at once are not supported.

## Screenshot

### Main & Validation
![SBOMcraft Main Window](docs/images/main.png)


### Compare
![Compare](docs/images/compare.png)


## Download

Executable files are available from the GitHub Releases page.

## System Requirements

- Windows 10 (64-bit)
- Windows 11 (64-bit)

No additional runtime installation is required.

The distributed executable includes all required Python runtime components.

## Important Notes

On first launch, Windows SmartScreen may display a warning because the application is currently unsigned.

Select:

**More info → Run anyway**

to start the application.

## Development

SBOMcraft is developed with the assistance of generative AI tools.

AI-generated code and validation logic are reviewed and tested before release.

## License

SPDX-License-Identifier: Apache-2.0

## Credits

Developed by XZ Manj