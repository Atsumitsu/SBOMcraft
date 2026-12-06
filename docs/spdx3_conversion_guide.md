# SBOMcraft SPDX 3.0.1 変換 利用手順書（変換仕様）

SBOMcraft で開いている SPDX 2.3 の SBOM を、SPDX 3.0.1 の JSON-LD に変換する機能の手順書です。
**SPDX 2.3 のどの項目が、どのように 3.0.1 へ変換されるか（そのまま / 形式が変わる / 補われる / 出力されない）** を中心にまとめています。

> **この機能は試験的（experimental）です。** 対応しているのは一部の項目だけです。出力されない項目は、[5 章](#5-出力されない項目)と[6 章](#6-変換結果の確認ログ欄のレポート)を必ず確認してください。

---

## 目次

1. [この機能でできること](#1-この機能でできること)
2. [操作手順](#2-操作手順)
3. [変換ダイアログの項目](#3-変換ダイアログの項目)
4. [項目別の変換仕様](#4-項目別の変換仕様)
5. [出力されない項目](#5-出力されない項目)
6. [変換結果の確認（ログ欄のレポート）](#6-変換結果の確認ログ欄のレポート)
7. [変換前に SPDX 2.3 側で整えておくとよい項目](#7-変換前に-spdx-23-側で整えておくとよい項目)
8. [既知の制限・注意事項](#8-既知の制限注意事項)
9. [変換後の確認（任意）](#9-変換後の確認任意)

### 記号の凡例

| 記号 | 意味 |
|---|---|
| ◎ | 値をそのまま引き継ぐ |
| ○ | 値の意味は同じで、表記や構造が変わる |
| △ | 元の値が無い、または使えないため、別の値が入る（補完・置換） |
| × | 出力されない |

---

## 1. この機能でできること

| 項目 | 内容 |
|---|---|
| 入力 | 現在 SBOMcraft で開いている SBOM（SPDX 2.3 JSON）。**未保存の編集内容を含みます** |
| 出力 | SPDX 3.0.1 の JSON-LD ファイル（`.jsonld` / `.json`） |
| 元のファイル | 変更されません。変換結果は別ファイルとして保存されます |
| 対象のプロファイル | Core / Software / ExpandedLicensing / SimpleLicensing |

### 変換の基本方針

- **値を勝手に補いません。** 元の SBOM に無い名前・バージョン・ハッシュ・purl などは、3.0.1 側でも「無い」まま出力します。欠けている項目は、CISA / NTIA の検証で検出できます。
  - 例外があります。[7 章](#7-変換前に-spdx-23-側で整えておくとよい項目)の「補われる項目」を参照してください。
- **SPDX 2.3 のパッケージ ID（`SPDXID`）は引き継ぎます。** 3.0.1 では IRI（URL の形式）に変わります。
- 3.0.1 に対応する項目が無い、または SBOMcraft が未対応の項目は、出力されません。**何が出力されなかったかは、ログ欄に要約が出ます。**

---

## 2. 操作手順

1. **[File] ▸ [Open SBOM JSON]** で、SPDX 2.3 の JSON を開きます。
2. メニューの **[Converter] ▸ [Export to SPDX 3.0 (JSON-LD)]** を選びます。
   - SBOM を読み込む前は選べません。
3. **変換ダイアログ**が開きます。内容を確認・修正して **[OK]** を押します（[3 章](#3-変換ダイアログの項目)）。
   - 赤く表示された項目は、元の SBOM から値を決められなかった項目です。
4. 保存先を指定します。既定のファイル名は `元のファイル名_spdx3.jsonld` です。
5. 完了すると、完了メッセージが出て、**コンソール欄に変換結果のレポート**が表示されます（[6 章](#6-変換結果の確認ログ欄のレポート)）。

---

## 3. 変換ダイアログの項目

SPDX 3.0.1 では、SBOM を作った人・ツール・日時・種類などの情報（CISA 2026 の最小要件）を明示する必要があります。
ダイアログの初期値は、元の SBOM から次のように決めます。

| 項目 | 3.0.1 での出力先 | 初期値の決め方 | 備考 |
|---|---|---|---|
| ドキュメント名 * | `SpdxDocument.name` / `software_Sbom.name` | 2.3 の `name`。無ければ `SBOM-Document` | |
| 作成者名 * | `CreationInfo.createdBy`（Person / Organization） | `creationInfo.creators` のうち、**最初の** `Person:` または `Organization:` | |
| 作成者タイプ | 同上 | 上記の接頭辞（`Person` / `Organization`）。無ければ `Organization` | |
| 生成ツール名 * | `CreationInfo.createdUsing`（Tool） | `creators` のうち、**最初の** `Tool:`（接頭辞は外して表示）。無ければ `SBOMcraft-<バージョン>` | 入力欄に `Tool:` は不要です |
| 作成日時 * | `CreationInfo.created` | 2.3 の `creationInfo.created` | 下記参照 |
| SBOM タイプ * | `software_Sbom.software_sbomType` | コメントの `Generation Context: <値>` から決める | 下記参照 |
| データライセンス | `SpdxDocument.dataLicense` | 2.3 の `dataLicense`（通常 `CC0-1.0`） | 選択肢: `CC0-1.0` / `Apache-2.0` / `MIT` / `NOASSERTION`。一覧に無い値だった場合は、選び直してください |
| コメント | `software_Sbom.comment` | 2.3 の `comment`（無ければ `creationInfo.comment`） | |
| 文書 ID（表示のみ） | `SpdxDocument.spdxId` | 元の `documentNamespace` + `-specv3/document0` | 編集できません |

`*` は必須です。**ドキュメント名・作成者名・生成ツール名・作成日時のどれかが空（または日時が不正）だと、[OK] は押せません。作成者名が `NOASSERTION` / `NONE` の場合も押せません。**

### 作成日時

- 3.0.1 の形式（UTC・秒単位の `YYYY-MM-DDThh:mm:ssZ`）に変換されます。例: `2026-01-01T09:00:00+09:00` → `2026-01-01T00:00:00Z`。タイムゾーンが無い値は UTC として扱います。
- **「現在の日時（出力時刻）を使う」** にチェックすると、[OK] を押した時刻になります。
- 元の値が無い、または日時として読めない場合は、最初からチェックが入ります。

### SBOM タイプ

- 選択肢は SPDX 3.0.1 の語彙です: `analyzed` / `build` / `deployed` / `design` / `runtime` / `source`。
- 2.3 のコメントに `Generation Context: Deployed` のような記述があれば、`deployed` が初期値になります（大文字小文字は区別しません）。
- コメントから決められない場合は `analyzed` が入り、**選択欄が赤く強調されます**。意味を確認して選んでください（選ぶと強調が消えます）。各値の意味は、選択肢にマウスを載せると表示されます。

### 作成者について

- CISA 2026 では、作成者は特定できる Person または Organization である必要があります。
- **作成者名に `NOASSERTION` または `NONE`（大文字小文字は区別しません）は使えません。** 入力欄が赤くなり、エラーメッセージが表示され、[OK] は押せません。これらの値では作成者の Agent が作られず、3.0.1 で必須の `createdBy`（1 件以上）が空になってしまうためです。なお、ダイアログを通さずに変換が呼ばれて作成者が空になった場合は、無効なファイルを書かず、変換がエラーで止まります。
- `unknown` は、警告が表示されますが [OK] は押せます。名前 `unknown` の作成者として、そのまま出力されます。

---

## 4. 項目別の変換仕様

### 4.1 文書全体と ID

| SPDX 2.3 | SPDX 3.0.1 | 変換 | 説明 |
|---|---|---|---|
| ドキュメント | `SpdxDocument` と `software_Sbom` の 2 つ | ○ | `SpdxDocument` が文書本体、`software_Sbom` が SBOM 本体です |
| `spdxVersion` | `CreationInfo.specVersion` = `3.0.1` | △ | 常に `3.0.1` になります |
| `dataLicense` | `SpdxDocument.dataLicense` | ○ | ダイアログで選んだ値が、ライセンス式の要素として出力されます |
| `name` | `name` | ◎ | ダイアログの値 |
| `comment` | `software_Sbom.comment` | ◎ | ダイアログの値。`SpdxDocument` 側には付きません |
| `creationInfo.created` | `CreationInfo.created` | ○ | [3 章](#作成日時)のとおり UTC に正規化されます |
| `creationInfo.creators` | `createdBy` / `createdUsing` | ○ | **作成者 1 件・ツール 1 件だけ**（ダイアログの値）。2 件目以降の creator は出力されません |
| `documentNamespace` | 要素 ID の基準 | ○ | 下記参照 |
| `SPDXID`（`SPDXRef-DOCUMENT`） | `software_Sbom` の ID | ○ | `<基準>#SPDXRef-DOCUMENT` |
| `documentDescribes` | — | × | 使いません（下記「ルート要素」参照） |
| `externalDocumentRefs` / `snippets` / `annotations`（文書直下） | — | × | **出力されず、ログのレポートにも出ません** |

**要素 ID の基準**

- 元の `documentNamespace` の末尾の `#` や `/` を除き、`-specv3` を付けたものが基準になります。
  - 例: `http://spdx.org/spdxdocs/Foo-1234` → 基準 `http://spdx.org/spdxdocs/Foo-1234-specv3`
- パッケージの ID は `<基準>#<SPDXID>`、文書（`SpdxDocument`）の ID は `<基準>/document0` です。
- 元に `documentNamespace` が無い（または `http(s)://` で始まらない）場合は、文書名と乱数から基準を作ります。**この場合は、変換のたびに ID が変わります。**
- 変換のときに新しく作る要素（Relationship・ライセンス式・Agent など）の ID も、この基準の下に付きます。

**ルート要素**

- `software_Sbom.rootElement` には、**パッケージ一覧の最初のパッケージ**が入ります。
- 2.3 の `DESCRIBES` や `documentDescribes` で示されたパッケージを探すわけではありません。ルートにしたいパッケージが先頭に無い場合は、ご注意ください。

### 4.2 パッケージ（`software_Package`）

2.3 の `packages` の各要素が、3.0.1 の `software_Package` になります（順序は元のまま）。

| SPDX 2.3 | SPDX 3.0.1 | 変換 | 説明 |
|---|---|---|---|
| `SPDXID` | `spdxId` | ○ | `<基準>#<SPDXID>`。`SPDXID` が無い場合は `<基準>#SPDXRef-Package-<連番>` |
| `name` | `name` | ◎ | **無い・空のときは、出力しません**（補いません） |
| `versionInfo` | `software_packageVersion` | ◎ | 同上 |
| `supplier` | `suppliedBy`（Agent） | ○ | [Agent の扱い](#agent組織人物ツールの扱い)を参照 |
| `originator` | `originatedBy`（Agent） | ○ | 同上 |
| `downloadLocation` | `software_downloadLocation` | ◎ | `NOASSERTION` / `NONE` / 空のときは**出力しません**（3.0.1 では、これらを表す値が使えないため） |
| `homepage` | `software_homePage` | ◎ | 同上 |
| `summary` | `summary` | ◎ | 空のときは出力しません |
| `comment` | `comment` | ◎ | 空のときは出力しません |
| `copyrightText` | `software_copyrightText` | ◎／△ | 値があればそのまま。**無い・空のときは `NOASSERTION` が入ります** |
| `checksums` | `verifiedUsing`（Hash） | ○ | [ハッシュ](#ハッシュ)を参照 |
| `externalRefs`（purl） | `software_packageUrl` | ○ | [外部参照](#外部参照externalrefs)を参照 |
| `externalRefs`（CPE） | `externalIdentifier` | ○ | 同上 |
| `externalRefs`（上記以外） | — | × | 種別ごとの件数がレポートに出ます |
| `licenseDeclared` / `licenseConcluded` | Relationship | ○ | [4.3 ライセンス](#43-ライセンス)を参照 |
| 上記以外の項目 | — | × | [5 章](#5-出力されない項目)を参照 |

#### Agent（組織・人物・ツール）の扱い

`supplier` / `originator` / 作成者の文字列は、`種別: 名前` の形で解釈され、**Agent 要素**（`Organization` / `Person` / `Tool`）になります。

| 2.3 の値 | 3.0.1 |
|---|---|
| `Organization: Example Corp` | `Organization`（名前 `Example Corp`） |
| `Person: Taro Yamada (taro@example.com)` | `Person`（名前は `Taro Yamada (taro@example.com)`。メールアドレスは名前に含まれたままで、分離されません） |
| `Tool: foo-1.0` | `Tool`（名前 `foo-1.0`） |
| `NOASSERTION` / `NONE` / `Organization: NOASSERTION` など | **Agent を作りません**（`suppliedBy` / `originatedBy` は出力されません） |
| `Foo: bar`（上記以外の接頭辞）、接頭辞なしの文字列 | `Organization` として扱います |

- 同じ種別・同じ名前の Agent は、1 つの要素にまとめられます。

#### ハッシュ

2.3 の `checksums` の各要素が、3.0.1 の `Hash`（`algorithm` と `hashValue`）になります。

- アルゴリズム名は、3.0.1 の表記に変わります（大文字小文字、`-`、`_` は区別しません）。

| 2.3 の `algorithm` | 3.0.1 の `algorithm` |
|---|---|
| `SHA1` / `SHA224` / `SHA256` / `SHA384` / `SHA512` | `sha1` / `sha224` / `sha256` / `sha384` / `sha512` |
| `SHA3-224` / `SHA3-256` / `SHA3-384` / `SHA3-512` | `sha3_224` / `sha3_256` / `sha3_384` / `sha3_512` |
| `BLAKE2b-256` / `BLAKE2b-384` / `BLAKE2b-512` | `blake2b256` / `blake2b384` / `blake2b512` |
| `BLAKE3` | `blake3` |
| `MD2` / `MD4` / `MD5` / `MD6` | `md2` / `md4` / `md5` / `md6` |
| `ADLER32` | `adler32` |
| 上記以外の名前 | `other` |
| **アルゴリズムの指定が空** | `other`（元の値を `sha256` などと偽らない。**警告が出ます**） |

- `checksumValue` が `NOASSERTION` / `NONE` / 空の要素は、出力されません。
- ハッシュが 1 件も残らない場合、`verifiedUsing` 自体が出力されません（ダミーは入れません）。

#### 外部参照（externalRefs）

| 2.3 の外部参照 | 3.0.1 | 変換 |
|---|---|---|
| `referenceType` が `purl`（または `referenceLocator` が `pkg:` で始まる） | `software_packageUrl` | ○ |
| `cpe23Type`（または `cpe:2.3:` で始まる） | `externalIdentifier`（`cpe23`） | ○ |
| `cpe22Type`（または `cpe:/` で始まる） | `externalIdentifier`（`cpe22`） | ○ |
| 上記以外（`advisory`、`url`、`npm`、`maven-central` など） | — | × |

- 外部参照の `referenceCategory` と `comment` は、出力されません。
- **purl が複数ある場合は、最初の 1 件だけが出力されます。2 件目以降は、レポートに出ないまま捨てられます。**
- 2.3 の外部参照に purl が無くても、パッケージに `packageUrl` / `purl` というキーがあり、値が `pkg:` で始まっていれば、それを使います。
- CPE は複数あれば、すべて出力されます。

### 4.3 ライセンス

2.3 ではパッケージの `licenseDeclared` / `licenseConcluded` というプロパティでしたが、3.0.1 では**パッケージとライセンスを結ぶ Relationship** で表します。

| 2.3 | 3.0.1 |
|---|---|
| `licenseDeclared` | `hasDeclaredLicense` の Relationship |
| `licenseConcluded` | `hasConcludedLicense` の Relationship |

**1 パッケージにつき、この 2 つの Relationship が必ず作られます**（元の項目が無くても作られます）。Relationship の向き先は、元の値によって次のように変わります。

| 2.3 の値 | Relationship の向き先（`to`） | 変換 |
|---|---|---|
| `MIT`、`Apache-2.0 OR MIT`、`GPL-2.0-only WITH Classpath-exception-2.0` など | ライセンス式の要素（`simplelicensing_LicenseExpression`）。式の文字列は**そのまま**入ります | ○ |
| `LicenseRef-xxx`（`hasExtractedLicensingInfos` に定義がある） | 該当のカスタムライセンス要素（[4.5](#45-抽出ライセンス情報hasextractedlicensinginfos)） | ○ |
| `NOASSERTION` | 「主張なし」を表す固定の IRI（`…/ExpandedLicensing/NoAssertionLicense`） | ○ |
| `NONE` | 「なし」を表す固定の IRI（`…/ExpandedLicensing/NoneLicense`） | ○ |
| **項目が無い・空** | `NOASSERTION` と同じ | △ |
| `http` で始まる IRI | その IRI をそのまま参照 | ◎ |

- **同じライセンス式は、1 つの要素にまとめられます**（式ごとに 1 要素）。
- 式の文字列は、検証も正規化もされません（SPDX License List との照合は、SBOMcraft の「License Check」で行えます）。
- **`LicenseRef-` が式の中に含まれる場合**（例: `MIT AND LicenseRef-x`）、またはカスタムライセンスの定義が無い `LicenseRef-` の場合は、式の文字列がそのまま入るだけで、カスタムライセンス要素との結び付きは作られません。
- `licenseComments` と `licenseInfoFromFiles` は出力されません。

### 4.4 Relationship（関係）

2.3 の `relationships` の各要素が、3.0.1 の `Relationship` になります。

| 2.3 | 3.0.1 | 変換 |
|---|---|---|
| `spdxElementId` | `from` | ○（ID が IRI になる） |
| `relatedSpdxElement` | `to`（1 件の配列） | ○ |
| `relationshipType` | `relationshipType` | ○（下表） |
| `comment` | — | × |

- 関係の**向きは入れ替えません。**
- 元・宛先のどちらかが、出力した要素（パッケージ・文書本体）に解決できない関係（ファイル、`NOASSERTION`、`NONE`、存在しない ID）は、**出力せず警告を出します。**
- 2.3 の `SPDXRef-DOCUMENT` は、`software_Sbom` を指します。

**関係タイプの変換**

2.3 の `UPPER_SNAKE_CASE` を `lowerCamelCase` にして、3.0.1 の語彙にあるものだけを採用します。

| 2.3 | 3.0.1 |
|---|---|
| `DEPENDS_ON` | `dependsOn` |
| `DESCRIBES` | `describes` |
| `CONTAINS` | `contains` |
| `GENERATES` | `generates` |
| `ANCESTOR_OF` | `ancestorOf` |
| `DESCENDANT_OF` | `descendantOf` |
| `HAS_PREREQUISITE` | `hasPrerequisite` |
| `OTHER` | `other` |

**上記以外のタイプは、すべて `other` になります。** 元のタイプ名は、その Relationship の `comment` に `Original relationshipType: <元の名前>` として残り、ログ欄に警告が出ます。意味の近い 3.0.1 のタイプがあっても、自動では置き換えません。`other` になる主なタイプは次のとおりです。

`DEPENDENCY_OF`、`BUILD_DEPENDENCY_OF`、`DEV_DEPENDENCY_OF`、`RUNTIME_DEPENDENCY_OF`、`TEST_DEPENDENCY_OF`、`OPTIONAL_DEPENDENCY_OF`、`PROVIDED_DEPENDENCY_OF`、`CONTAINED_BY`、`DESCRIBED_BY`、`GENERATED_FROM`、`STATIC_LINK`、`DYNAMIC_LINK`、`COPY_OF`、`VARIANT_OF`、`PATCH_FOR`、`PATCH_APPLIED`、`AMENDS`、`PACKAGE_OF`、`DISTRIBUTION_ARTIFACT`、`EXPANDED_FROM_ARCHIVE`、`FILE_ADDED`、`FILE_DELETED`、`FILE_MODIFIED`、`DATA_FILE_OF`、`TEST_OF`、`TEST_CASE_OF`、`TEST_TOOL_OF`、`BUILD_TOOL_OF`、`DEV_TOOL_OF`、`EXAMPLE_OF`、`DOCUMENTATION_OF`、`SPECIFICATION_FOR`、`REQUIREMENT_DESCRIPTION_FOR`、`METAFILE_OF`、`DEPENDENCY_MANIFEST_OF`、`OPTIONAL_COMPONENT_OF`、`PREREQUISITE_FOR`

> 依存関係を `DEPENDENCY_OF` 系で表している SBOM は、変換後に依存関係が `other` になります。変換前に、SBOMcraft の「Relationship の編集」（`DEPENDS_ON` で表示）で整えておくことをおすすめします。

### 4.5 抽出ライセンス情報（hasExtractedLicensingInfos）

2.3 の `hasExtractedLicensingInfos` の各要素が、3.0.1 の `expandedlicensing_CustomLicense` になります。

| 2.3 | 3.0.1 | 変換 |
|---|---|---|
| `licenseId`（`LicenseRef-xxx`） | `spdxId`（`<基準>#LicenseRef-xxx`） | ○ |
| `name` | `name`（無ければ `Custom License`） | ◎／△ |
| `extractedText` | `simplelicensing_licenseText`（無ければ空文字列） | ◎ |
| `comment` | `comment` | ◎ |
| `seeAlsos` | — | × |

### 4.6 ファイル・スニペット・注釈

| SPDX 2.3 | 結果 |
|---|---|
| `files`（ファイル情報） | **出力されません。** ログに「出力しなかったノード: file×件数」と出ます |
| `snippets` / `annotations` / `externalDocumentRefs`（文書直下） | 出力されません。**ログのレポートには出ません** |

---

## 5. 出力されない項目

### 5.1 パッケージの項目

次の項目は、値があっても 3.0.1 に出力されません。ログ欄に、項目名と件数が出ます（値が空の項目は数えません）。

| 項目 | 備考 |
|---|---|
| `filesAnalyzed` | 3.0.1 に対応するプロパティが無い |
| `description` | |
| `sourceInfo` | |
| `packageFileName` | |
| `primaryPackagePurpose` | |
| `releaseDate` / `builtDate` / `validUntilDate` | |
| `licenseComments` | |
| `licenseInfoFromFiles` | |
| `attributionTexts` | |
| `hasFiles` | |
| `annotations` | |
| `packageVerificationCode` | |
| その他の項目（独自のキーなど） | |

### 5.2 ログのレポートに出ずに捨てられるもの

次のものは出力されませんが、**ログ欄のレポートには件数が出ません**。変換結果を確認するときの参考にしてください。

- 文書直下の `snippets` / `annotations` / `externalDocumentRefs` / `documentDescribes`
- 作成者・ツール以外の `creators`（作成者 1 件・ツール 1 件だけが出力されます）
- 2 件目以降の purl
- 外部参照の `referenceCategory` と `comment`
- Relationship の `comment`
- 抽出ライセンス情報の `seeAlsos`

---

## 6. 変換結果の確認（ログ欄のレポート）

変換が終わると、画面下部のコンソール欄に、次の内容が出ます。

| 表示 | 内容 |
|---|---|
| `SPDX 3.0.1 に変換しました: Package N / Relationship N / ライセンス関係 N / カスタムライセンス N / Agent N` | 出力した要素の件数。「ライセンス関係」は、`hasDeclaredLicense` と `hasConcludedLicense` の合計（パッケージ数 × 2）です |
| `文書 ID: …` | 出力した文書（`SpdxDocument`）の ID |
| `3.0.1 に出力しなかった Package のプロパティ: 項目名×件数, …` | [5.1](#51-パッケージの項目)の項目（件数の多い上位 5 件。残りは「ほか N 件」） |
| `3.0.1 に出力しなかった externalRefs の種別: 種別×件数, …` | purl・CPE 以外の外部参照 |
| `3.0.1 に出力しなかったノード: file×件数` | ファイル情報など |
| `変換時の警告が N 件あります:` | 関係タイプを `other` にした場合、宛先・元が出力した要素に無い関係を出力しなかった場合、ハッシュの algorithm が空で `other` にした場合など（最大 10 件を表示。残りは「ほか N 件」） |

「出力しなかった…」の行は、該当するものが無ければ表示されません。

---

## 7. 変換前に SPDX 2.3 側で整えておくとよい項目

CISA 2026 の最小要件に関わる項目です。**元の SBOM に値が無いと、3.0.1 でも無いまま出力されます**（SBOMcraft の Validation の CISA2026 を先に実行すると、不足を確認できます）。

| 項目 | 2.3 で確認する場所 | 値が無い場合の変換結果 |
|---|---|---|
| コンポーネント名 | `name` | `name` が出力されない |
| バージョン | `versionInfo` | `software_packageVersion` が出力されない |
| 供給者 | `supplier`（または `originator`） | `suppliedBy` / `originatedBy` が出力されない。`NOASSERTION` も同じ |
| 識別子 | `externalRefs` の purl または CPE | `software_packageUrl` / `externalIdentifier` が出力されない |
| ハッシュ | `checksums`（各要素の `algorithm` も必須） | `verifiedUsing` が出力されない。`algorithm` が空の要素は、Validation（CISA2026）でエラーになります |
| ライセンス | `licenseDeclared` / `licenseConcluded` | `NOASSERTION` のライセンス関係が作られる |
| 依存関係 | `relationships`（`DEPENDS_ON` など） | Relationship が出力されない |
| 作成者 | `creationInfo.creators` の `Person:` / `Organization:` | ダイアログで入力が必要（入力しないと [OK] を押せない） |
| 生成ツール | `creationInfo.creators` の `Tool:` | ダイアログで入力が必要（既定は `SBOMcraft-<バージョン>`） |
| 作成日時 | `creationInfo.created` | ダイアログの既定が「現在の日時」になる |
| 生成の段階 | コメントの `Generation Context: Deployed` など | SBOM タイプが赤く強調され、選択が必要 |

### 値が補われる・置き換わる項目（まとめ）

| 状況 | 入る値 |
|---|---|
| `copyrightText` が無い・空 | `NOASSERTION` |
| `licenseDeclared` / `licenseConcluded` が無い・空 | `NOASSERTION` のライセンス関係 |
| ハッシュの `algorithm` が空 | `other`（警告が出る） |
| 作成日時が無い・読めない | 現在の日時（出力時刻） |
| 関係タイプが 3.0.1 の語彙に無い | `other`（元の名前は `comment` に残る） |
| `spdxVersion` | `3.0.1` |

---

## 8. 既知の制限・注意事項

- **試験的機能です。** 変換結果を、他のツールで読み込んだり検証したりする前に、[9 章](#9-変換後の確認任意)の確認をおすすめします。
- **ファイルを指す Relationship は出力されません。** ファイル情報を出力しないため、`CONTAINS` などでファイルを指す関係は、警告を出して省略します（存在しない要素を参照する関係を出すと、SHACL 検証に失敗するためです）。ファイルを使っている SBOM では、関係が減る点にご注意ください。
- **宛先または元が `NOASSERTION` / `NONE` / 存在しない ID の Relationship も、同じく出力されません**（警告が出ます）。
- **ルート要素は、先頭のパッケージ**です（[4.1](#41-文書全体と-id)）。
- **複合ライセンス式の中の `LicenseRef-`** は、カスタムライセンスと結び付きません（[4.3](#43-ライセンス)）。
- 元に `documentNamespace` が無い場合、**変換のたびに ID が変わります**。同じ SBOM の変換結果を比較する場合は、ご注意ください。
- 変換の対象は、**メモリ上の現在の内容（未保存の編集を含む）**です。元のファイルとは内容が異なる場合があります。
- 変換結果は、SBOMcraft では読み込めません（入力は SPDX 2.3 のみです）。

---

## 9. 変換後の確認（任意）

JSON Schema と SPDX 公式のバリデーターで、出力ファイルを確認できます。

```
check-jsonschema --verbose --schemafile spdx-json-schema.json <出力ファイル>
spdx3-validate --json <出力ファイル>
```

- `spdx-json-schema.json` は、SPDX 3.0.1 の JSON Schema です（リポジトリの `spdx_models/v3.0.1/` にあります）。
- `check-jsonschema` は `pip install check-jsonschema` で入ります。`spdx3-validate` の入手方法は、SPDX のプロジェクトのページをご確認ください。
- これらのツールで指摘が出た場合は、[8 章](#8-既知の制限注意事項)の制限に該当しないか確認してください。

### 検証の実績

次の最小サンプル 8 件（ライセンスの NOASSERTION / NONE、supplier の欠落、name・version・hash・purl の欠落、外部参照、関係タイプ、ファイル、documentNamespace なし、LicenseRef-）を変換し、`check-jsonschema` 0.40.0 と `spdx3-validate` 0.0.7 の両方を通過することを確認しています（2026-12-06）。作成者が `NOASSERTION` のサンプルは、変換が書き出し前にエラーで止まります。これは、確認した範囲の結果であり、すべての SBOM での適合を保証するものではありません。
