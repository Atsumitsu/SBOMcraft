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
10. [公式の v2.3 → v3.0 変換ガイドとの対応](#10-公式の-v23--v30-変換ガイドとの対応)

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
| 変換規則の根拠 | 公式の [v2.3 → v3.0 の差分](https://spdx.github.io/using/diff/v2.3-v3.0/) と、3.0.1 の JSON Schema（[10 章](#10-公式の-v23--v30-変換ガイドとの対応)） |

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
| 作成者名 * | `CreationInfo.createdBy`（Person / Organization） | `creationInfo.creators` のうち、**最初の** `Person:` または `Organization:` | 元の `creators` の残りも、作成者・ツールとして追加で出力されます（[4.1](#41-文書全体と-id)） |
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
| `comment` | `software_Sbom.comment` と `SpdxDocument.comment` | ◎ | ダイアログの値。両方に付きます |
| `creationInfo.created` | `CreationInfo.created` | ○ | [3 章](#作成日時)のとおり UTC に正規化されます |
| `creationInfo.creators` | `createdBy` / `createdUsing` | ○ | ダイアログの作成者・ツールを先頭に、元の `creators` すべてを出力します（`Tool:` は `createdUsing`、それ以外は `createdBy`）。同じ種別・名前は 1 つにまとまります |
| `creationInfo.licenseListVersion` | `simplelicensing_licenseListVersion` | ○ | `3.25` → `3.25.0` のように SemVer にして、ライセンス式の要素に付けます。SemVer にできない値は出力せず警告します |
| `documentNamespace` | 要素 ID の基準 | ○ | 下記参照 |
| `SPDXID`（`SPDXRef-DOCUMENT`） | `software_Sbom` の ID | ○ | `<基準>#SPDXRef-DOCUMENT` |
| `documentDescribes` | `describes` の Relationship とルート要素 | ○ | 同じ内容の `DESCRIBES` 関係が無いものだけ、`SpdxDocument` から宛先への `describes` を作ります（下記「ルート要素」参照） |
| `externalDocumentRefs` / `snippets` / `annotations`（文書直下） | — | × | 出力されません。件数がログのレポートに出ます |

**要素 ID の基準**

- 元の `documentNamespace` の末尾の `#` や `/` を除き、`-specv3` を付けたものが基準になります。
  - 例: `http://spdx.org/spdxdocs/Foo-1234` → 基準 `http://spdx.org/spdxdocs/Foo-1234-specv3`
- パッケージの ID は `<基準>#<SPDXID>`、文書（`SpdxDocument`）の ID は `<基準>/document0` です。
- 元に `documentNamespace` が無い（または `http(s)://` で始まらない）場合は、文書名と乱数から基準を作ります。**この場合は、変換のたびに ID が変わります。**
- 変換のときに新しく作る要素（Relationship・ライセンス式・Agent など）の ID も、この基準の下に付きます。

**ルート要素**

- `software_Sbom.rootElement` には、**文書が `DESCRIBES` するパッケージ**が入ります。
  - `SPDXRef-DOCUMENT` からの `DESCRIBES`、`SPDXRef-DOCUMENT` への `DESCRIBED_BY`、`documentDescribes` のどれで示されたものでも対象です（複数あれば複数）。
  - 該当が無い場合は、**パッケージ一覧の最初のパッケージ**をルートにして、警告を出します。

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
| `description` | `description` | ◎ | 同上 |
| `sourceInfo` | `software_sourceInfo` | ◎ | 同上 |
| `comment` | `comment` | ◎ | 同上 |
| `attributionTexts` | `software_attributionText` | ◎ | 空の要素は除きます |
| `releaseDate` / `builtDate` / `validUntilDate` | `releaseTime` / `builtTime` / `validUntilTime` | ○ | UTC の `YYYY-MM-DDThh:mm:ssZ` にします。読めない値は出力せず警告します |
| `primaryPackagePurpose` | `software_primaryPurpose` | ○ | `LIBRARY` → `library`、`OPERATING-SYSTEM` → `operatingSystem` のように変換します。語彙に無い値は出力せず警告します |
| `copyrightText` | `software_copyrightText` | ◎／△ | 値があればそのまま。**無い・空のときは `NOASSERTION` が入ります** |
| `checksums` | `verifiedUsing`（Hash） | ○ | [ハッシュ](#ハッシュ)を参照 |
| `packageVerificationCode` | `verifiedUsing`（PackageVerificationCode） | ○ | アルゴリズムは `sha1`。除外ファイルも引き継ぎます |
| `externalRefs` | `software_packageUrl` / `externalIdentifier` / `software_contentIdentifier` / `externalRef` | ○ | [外部参照](#外部参照externalrefs)を参照 |
| `licenseDeclared` / `licenseConcluded` / `licenseComments` | Relationship | ○ | [4.3 ライセンス](#43-ライセンス)を参照 |
| 上記以外の項目 | — | × | [5 章](#5-出力されない項目)を参照 |

#### Agent（組織・人物・ツール）の扱い

`supplier` / `originator` / 作成者の文字列は、`種別: 名前` の形で解釈され、**Agent 要素**になります。

| 2.3 の値 | 3.0.1 |
|---|---|
| `Organization: Example Corp` | `Organization`（名前 `Example Corp`） |
| `Person: Taro Yamada (taro@example.com)` | `Person`（名前 `Taro Yamada`）。メールアドレスは、その Agent の `externalIdentifier`（`email`）になります。`<taro@example.com>` の形式も同じです |
| `Tool: foo-1.0` | `Tool`（名前 `foo-1.0`）。`supplier` / `originator` に書かれていた場合は、`suppliedBy` / `originatedBy` が Agent 限定のため `SoftwareAgent` にして、警告します |
| `NOASSERTION` / `NONE` / `Organization: NOASSERTION` など | **Agent を作りません**（`suppliedBy` / `originatedBy` は出力されません） |
| 接頭辞が無い、または `Person` / `Organization` / `Tool` 以外の接頭辞（`Foo Corp`、`Foo: bar` など） | `Agent`（名前は文字列全体）。`Organization` と推測はしません |

- 同じ種別・同じ名前（・同じメール）の Agent は、1 つの要素にまとめられます。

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
| `purl`（または `referenceLocator` が `pkg:` で始まる）で、パッケージ内に 1 件だけ、かつ `comment` が無い | `software_packageUrl` | ○ |
| `purl` で、2 件以上ある、または `comment` がある | `externalIdentifier`（`packageUrl`）。`comment` も引き継ぐ | ○ |
| `cpe23Type`（または `cpe:2.3:` で始まる） | `externalIdentifier`（`cpe23`） | ○ |
| `cpe22Type`（または `cpe:/` で始まる） | `externalIdentifier`（`cpe22`） | ○ |
| `swid` | `externalIdentifier`（`swid`） | ○ |
| `gitoid` | `software_contentIdentifier`（`gitoid`） | ○ |
| `swh` | `software_contentIdentifier`（`swhid`） | ○ |
| `url` | `externalRef`（`securityOther`） | ○ |
| `advisory` / `fix` | `externalRef`（`securityAdvisory` / `securityFix`） | ○ |
| `maven-central` / `npm` / `nuget` / `bower` | `externalRef`（`mavenCentral` / `npm` / `nuget` / `bower`） | ○ |
| 上記以外の `referenceType` | `externalRef`。`referenceCategory` が `SECURITY` なら `securityOther`、それ以外は `other`。元の型名は `comment` に `Original referenceType: …` として残る | △ |

- `externalRef` には、`locator`（`referenceLocator` の値）と `comment` が引き継がれます。
- `referenceCategory` は、出力されません（3.0.1 では型で表すため。上の変換で `SECURITY` を `securityOther` にするときだけ参照します）。
- `referenceLocator` が空の外部参照は、出力されません（レポートに `(locator なし)` として数えます）。
- 2.3 の外部参照に purl が無くても、パッケージに `packageUrl` / `purl` というキーがあり、値が `pkg:` で始まっていれば、それを使います。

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
- **`LicenseRef-` が式の中に含まれる場合**（例: `MIT AND LicenseRef-x`）、その `LicenseRef-x` が文書内のカスタムライセンスなら、ライセンス式の要素の `simplelicensing_customIdToUri` で IRI と結び付けます。定義が無い `LicenseRef-` は、式の文字列がそのまま入るだけです。
- `licenseComments` は、`hasConcludedLicense` の Relationship の `comment` に入ります（結論に対するコメントのため）。
- `licenseInfoFromFiles` は出力されません（3.0 で廃止）。

### 4.4 Relationship（関係）

2.3 の `relationships` の各要素が、3.0.1 の `Relationship` になります。

| 2.3 | 3.0.1 | 変換 |
|---|---|---|
| `spdxElementId` | `from` | ○（ID が IRI になる） |
| `relatedSpdxElement` | `to`（1 件の配列） | ○ |
| `relationshipType` | `relationshipType`（と、必要なら `scope`） | ○（下表） |
| `comment` | `comment` | ◎ |

- 元・宛先のどちらかが、出力した要素（パッケージ・文書本体）に解決できない関係（ファイル、存在しない ID）は、**出力せず警告を出します。**
- 2.3 の `SPDXRef-DOCUMENT` は、`software_Sbom` を指します。
- **`relatedSpdxElement` が `NONE` / `NOASSERTION` の関係**は、`completeness`（`NONE` → `complete`、`NOASSERTION` → `noAssertion`）を付けて、`to` に 3.0.1 の予約個体（`NoneElement` / `NoAssertionElement`）を入れます。向きを入れ替える型（下表の「入替」）の場合は、出力せず警告します。
  - この変換は、`check-jsonschema` と `spdx3-validate` の両方を通過することを確認しています（[9 章](#9-変換後の確認任意)）。出力したくない場合は、`core/spdx3_exporter.py` の `EMIT_NONE_ASSERTION_RELATIONSHIPS` を `False` にすると、出力しなくなります。

**関係タイプの変換**（公式の対応表）

「入替」は、`from` と `to` を入れ替えることを示します。「スコープ」がある型は `LifecycleScopedRelationship` になり、`scope` が付きます。

| 2.3 | 3.0.1 | 入替 | スコープ |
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

- 3.0.1 の表記（`dependsOn` など）で書かれている型は、そのまま使います。
- **上記に無い型は `other` になります。** 元の型名は `comment` に `Original relationshipType: <元の名前>` として残り、ログ欄に警告が出ます。
- 2.3 の `documentDescribes` は、`DESCRIBES` 関係と同じ意味として扱います（[4.1](#41-文書全体と-id)）。

### 4.5 抽出ライセンス情報（hasExtractedLicensingInfos）

2.3 の `hasExtractedLicensingInfos` の各要素が、3.0.1 の `expandedlicensing_CustomLicense` になります。

| 2.3 | 3.0.1 | 変換 |
|---|---|---|
| `licenseId`（`LicenseRef-xxx`） | `spdxId`（`<基準>#LicenseRef-xxx`） | ○ |
| `name` | `name`（無ければ `Custom License`） | ◎／△ |
| `extractedText` | `simplelicensing_licenseText`（無ければ空文字列） | ◎ |
| `comment` | `comment` | ◎ |
| `seeAlsos` | `expandedlicensing_seeAlso` | ◎ |

### 4.6 ファイル・スニペット・注釈

| SPDX 2.3 | 結果 |
|---|---|
| `files`（ファイル情報） | **出力されません。** ログに「出力しなかったノード: file×件数」と出ます |
| `snippets` / `annotations` / `externalDocumentRefs`（文書直下） | 出力されません。件数がログのレポートに出ます |

---

## 5. 出力されない項目

### 5.1 パッケージの項目

次の項目は、値があっても 3.0.1 に出力されません。ログ欄に、項目名と件数が出ます（値が空の項目は数えません）。

| 項目 | 備考 |
|---|---|
| `filesAnalyzed` | 3.0 で廃止（対応するプロパティが無い） |
| `packageFileName` | 公式の規則では File と `hasDistributionArtifact` で表すが、File 未対応のため出力しない |
| `licenseInfoFromFiles` | 3.0 で廃止（公式は Annotation での記録を推奨するが、Annotation 未対応） |
| `hasFiles` | File 未対応 |
| `annotations` | Annotation 未対応 |
| その他の項目（独自のキーなど） | |

### 5.2 文書の項目・ノード

| 項目 | 備考 |
|---|---|
| `files`（ファイル情報） | File 未対応。ログに「出力しなかったノード: file×件数」と出ます |
| `snippets` / `annotations` / `externalDocumentRefs`（文書直下） | 未対応。ログに「3.0.1 に出力しなかった文書の項目」として件数が出ます |

### 5.3 項目の一部だけが出力されないもの（ログには出ません）

- 外部参照の `referenceCategory`（[4.2](#外部参照externalrefs)）
- 関係を出力しなかった場合の元の関係（警告は出ます）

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
| `3.0.1 に出力しなかった文書の項目: snippets×件数, …` | 文書直下の `snippets` / `annotations` / `externalDocumentRefs` |
| `変換時の警告が N 件あります:` | 関係タイプを `other` にした場合、宛先・元が出力した要素に無い関係を出力しなかった場合、ハッシュの algorithm が空で `other` にした場合、日付・purpose を変換できなかった場合、`supplier` に `Tool:` が書かれていた場合、ルート要素を先頭のパッケージにした場合など（最大 10 件を表示。残りは「ほか N 件」） |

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
| ルート要素 | `SPDXRef-DOCUMENT` からの `DESCRIBES`、または `documentDescribes` | 先頭のパッケージがルートになる（警告が出る） |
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
| 関係タイプが対応表に無い | `other`（元の名前は `comment` に残る） |
| ルート要素を示す関係が無い | 先頭のパッケージ（警告が出る） |
| `referenceType` が未知の外部参照 | `externalRef`（`securityOther` または `other`。元の名前は `comment` に残る） |
| `spdxVersion` | `3.0.1` |

---

## 8. 既知の制限・注意事項

- **試験的機能です。** 変換結果を、他のツールで読み込んだり検証したりする前に、[9 章](#9-変換後の確認任意)の確認をおすすめします。
- **ファイルを指す Relationship は出力されません。** ファイル情報を出力しないため、`CONTAINS` などでファイルを指す関係は、警告を出して省略します（存在しない要素を参照する関係を出すと、SHACL 検証に失敗するためです）。ファイルを使っている SBOM では、関係が減る点にご注意ください。
- **元が `NOASSERTION` / `NONE` / 存在しない ID の Relationship**、**宛先が存在しない ID の Relationship** も、同じく出力されません（警告が出ます）。宛先が `NONE` / `NOASSERTION` の関係は、`completeness` で表します（[4.4](#44-relationship関係)）。
- **ルート要素**は、`DESCRIBES` / `documentDescribes` で示されたパッケージで、無ければ先頭のパッケージです（[4.1](#41-文書全体と-id)）。
- **`downloadLocation` / `homepage` が `NOASSERTION` / `NONE` のとき**は、出力しません。SPDX の公式オンラインツールは、これらを文字列で出力する場合があります。
- **File・Annotation・Snippet・`externalDocumentRefs`** は未対応です。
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

### 見直し後の検証（2026-12-10）

公式の変換規則に合わせた見直し（関係タイプの対応表、外部参照、日付・purpose、Agent、ルート要素、`NONE` / `NOASSERTION` の関係、`customIdToUri` など）のあと、次の 2 件の変換結果を、`check-jsonschema` と `spdx3-validate` の両方で検証し、エラーなしで通過することを確認しています。

| サンプル | 内容 |
|---|---|
| 実 SBOM（SBOMcraft 0.7.8.0 の SBOM） | 17 パッケージ・20 関係・抽出ライセンス 1 件 |
| 合成サンプル | 関係の入れ替えとスコープ、`NONE` / `NOASSERTION` を宛先とする関係、未知の関係タイプ（`other`）、メール付き Agent、種別不明の Agent、`supplier` の `Tool:`（`SoftwareAgent`）、複数の purl・cpe23・swid・gitoid・advisory・未知の `referenceType`、`packageVerificationCode`、日付・purpose、`LicenseRef-` を含む複合ライセンス式（`customIdToUri`）、`licenseListVersion`、`licenseComments`、`documentDescribes`、複数の `creators` |

これも、確認した範囲の結果であり、すべての SBOM での適合を保証するものではありません。上のサンプルに含まれない入力（例: `DEPENDENCY_OF` 系以外の入れ替え型、ファイルを指す関係など）は、単体テストで語彙・参照の整合を確認しているのみです。

---

## 10. 公式の v2.3 → v3.0 変換ガイドとの対応

[公式の差分ページ](https://spdx.github.io/using/diff/v2.3-v3.0/)に書かれた変換規則への対応状況です。

| 公式の変換 | 状況 |
|---|---|
| Relationship の型の対応表（入れ替え・LifecycleScope） | 対応（[4.4](#44-relationship関係)） |
| `NONE` / `NOASSERTION` を宛先とする関係（`completeness`） | 対応 |
| Agent: Person / Organization / Tool の分解、メールの `externalIdentifier` 化 | 対応 |
| Agent: 種別が不明なものは `Agent` | 対応 |
| ExternalIdentifier: cpe22 / cpe23 / swid / packageUrl | 対応 |
| ContentIdentifier: gitoid / swhid | 対応 |
| ExternalRef: その他の外部参照、`url` → `securityOther` | 対応 |
| packageUrl: 単独で `comment` の無い purl のみ | 対応 |
| 日付: `releaseDate` / `builtDate` / `validUntilDate` | 対応 |
| `primaryPackagePurpose` → `software_primaryPurpose` | 対応 |
| `licenseListVersion` の SemVer 化 | 対応 |
| ExtractedLicenseInfo → CustomLicense（`seeAlsos` を含む） | 対応 |
| `checksums` → `verifiedUsing`（Hash）、`packageVerificationCode` | 対応 |
| `filesAnalyzed`、`licenseInfoFromFiles` の廃止 | 公式どおり（出力しない） |
| Annotation（`subject` を持つ独立した要素） | **未対応** |
| File（`FileType` → `contentType` / `softwarePurpose`、`fileContributor`、ファイルを指す Relationship） | **未対応** |
| Snippet | **未対応** |
| `packageFileName` → File と `hasDistributionArtifact` | **未対応** |
| `externalDocumentRefs` → NamespaceMap / ExternalMap | **未対応** |
