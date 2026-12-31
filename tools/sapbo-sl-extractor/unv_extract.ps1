<#
.SYNOPSIS
  .unv universe extractor for Ontology Studio (Universe Designer COM SDK).

.DESCRIPTION
  The Semantic Layer Java SDK only opens .unx universes, and the REST API doesn't expose a universe's tables and
  joins. Legacy .unv universes (Universe Designer / UDT) are read here through Designer's COM automation
  ("Designer.Application"), which ships with the SAP BO client tools on Windows. For each universe it writes
  <out>\<universe>\universe.json in the extract-bundle format (docs/sapbo/extract-bundle.md): tables, aliases,
  derived tables, columns, joins with cardinality, contexts, classes and objects with their SQL, and predefined
  conditions. Add the files to the repository scan in Ontology Studio, or pass them to
  `python -m modules.sapbo repo --add <out>`.

  Status: written against the documented Designer object model; not yet run against a real BO 4.x CMS. Properties
  that differ on a release are read defensively and listed under "notes" in manifest.json.

.EXAMPLE
  $env:BO_PASSWORD = '********'
  .\unv_extract.ps1 -Cms bo-cms:6400 -User svc_ossie -Folder "Finance" -Universe "Legacy Sales" -Out C:\sapbo-extracts
  # every .unv the repository scan found (staging\bo_universes.csv from `python -m modules.sapbo repo`):
  .\unv_extract.ps1 -Cms bo-cms:6400 -User svc_ossie -List runs\repo\staging\bo_universes.csv -Out C:\sapbo-extracts
  .\unv_extract.ps1 -File "C:\universes\Legacy Sales.unv" -Out C:\sapbo-extracts      # a local file, no CMS logon
#>
param(
  [string]$Cms = $env:BO_CMS,
  [string]$User = $env:BO_USER,
  [string]$Auth = "secEnterprise",
  [string]$Folder = "",
  [string]$Universe = "",
  [string]$File = "",
  [string]$List = "",
  [string]$Out = "sapbo-extracts"
)
$ErrorActionPreference = "Stop"
$notes = New-Object System.Collections.ArrayList

function Get-Prop($o, [string[]]$names) {
  foreach ($n in $names) {
    try { $v = $o.$n; if ($null -ne $v) { return $v } } catch { [void]$notes.Add("$n : $($_.Exception.Message)") }
  }
  return $null
}

function Get-Cardinality($j) {
  $c = "$(Get-Prop $j @('Cardinality'))".ToUpper() -replace '[_ ]', ''
  # dsManyToOne / dsOneToMany / dsOneToOne / dsManyToMany (names or their numeric values on some releases)
  if ($c -match 'MANYTOONE|^DSN1$') { return "N-1" }
  if ($c -match 'ONETOMANY|^DS1N$') { return "1-N" }
  if ($c -match 'ONETOONE|^DS11$') { return "1-1" }
  if ($c -match 'MANYTOMANY|^DSNN$') { return "N-N" }
  return $null
}

function Get-Kind($o) {
  $q = "$(Get-Prop $o @('Qualification'))"
  if ($q -match 'Measure' -or $q -eq '2') { return "Measure" }
  if ($q -match 'Detail' -or $q -eq '3') { return "Attribute" }
  return "Dimension"
}

function Walk-Class($cls, [string]$path, $items) {
  $p = "$path\$($cls.Name)"
  foreach ($o in @($cls.Objects)) {
    $kind = Get-Kind $o
    $it = [ordered]@{ id = "$p\$($o.Name)"; type = $kind; path = $p; name = $o.Name
      description = "$(Get-Prop $o @('Description'))"; state = "Active"
      hidden = -not [bool](Get-Prop $o @('Show')); select = "$(Get-Prop $o @('Select'))"
      dataType = "$(Get-Prop $o @('Type'))" }
    $where = "$(Get-Prop $o @('Where'))"
    if ($where.Trim()) { $it.where = $where }
    if ($kind -eq "Measure") {
      $agg = "$(Get-Prop $o @('AggregateFunction', 'ProjectionFunction'))"
      $it.projection = if ($agg) { $agg -replace '^ds', '' -replace 'Function$', '' } else { "Sum" }
      if (-not $agg) { $it.projection_assumed = $true }
    } else { $it.projection = "None" }
    if ([bool](Get-Prop $o @('HasListOfValues'))) { $it.lov = @{ name = "LOV $($o.Name)" } }
    [void]$items.Add($it)
  }
  foreach ($c in @(Get-Prop $cls @('PredefinedConditions', 'Conditions'))) {
    if ($null -eq $c) { continue }
    [void]$items.Add([ordered]@{ id = "$p\$($c.Name)"; type = "Filter"; path = $p; name = $c.Name
      description = "$(Get-Prop $c @('Description'))"; state = "Active"; hidden = $false
      where = "$(Get-Prop $c @('Where'))" })
  }
  foreach ($sub in @($cls.Classes)) { if ($null -ne $sub) { Walk-Class $sub $p $items } }
}

function Export-Universe($u, [string]$outDir) {
  $name = "$(Get-Prop $u @('LongName', 'Name'))" -replace '\.unv$', ''
  $tables = New-Object System.Collections.ArrayList
  foreach ($t in @($u.Tables)) {
    $m = [ordered]@{ id = $t.Name; name = $t.Name; type = "table"
      qualifier = "$(Get-Prop $t @('Owner', 'Qualifier'))" }
    if ([bool](Get-Prop $t @('IsAlias'))) { $m.type = "alias"; $m.aliasOf = "$(Get-Prop $t @('OriginalTable'))" }
    if ([bool](Get-Prop $t @('IsDerived'))) { $m.type = "derived"; $m.sql = "$(Get-Prop $t @('SqlOfDerivedTable', 'Sql'))" }
    $m.columns = @(foreach ($c in @($t.Columns)) { [ordered]@{ name = $c.Name; dataType = "$(Get-Prop $c @('Type'))" } })
    [void]$tables.Add($m)
  }
  $joins = New-Object System.Collections.ArrayList
  $n = 0
  foreach ($j in @($u.Joins)) {
    $n++
    [void]$joins.Add([ordered]@{ id = "J$n"; expression = "$(Get-Prop $j @('Expression'))"
      cardinality = (Get-Cardinality $j); outer = $false; shortcut = [bool](Get-Prop $j @('IsShortcut')) })
  }
  $contexts = @(foreach ($c in @($u.Contexts)) {
    $ids = @(foreach ($cj in @($c.Joins)) {
      $e = "$(Get-Prop $cj @('Expression'))"
      ($joins | Where-Object { $_.expression -eq $e } | Select-Object -First 1).id })
    [ordered]@{ id = "C_$($c.Name -replace '[^A-Za-z0-9]+', '_')"; name = $c.Name
      description = "$(Get-Prop $c @('Description'))"; joins = @($ids | Where-Object { $_ }) } })
  $items = New-Object System.Collections.ArrayList
  foreach ($cls in @($u.Classes)) { Walk-Class $cls $name $items }
  $conn = "$(Get-Prop $u @('Connection'))"
  $doc = [ordered]@{ id = $name; name = $name; type = "unv"; description = "$(Get-Prop $u @('Description'))"
    connection = [ordered]@{ name = $conn; dialect = ""; qualifier = $null }
    dataFoundation = [ordered]@{ tables = $tables; joins = $joins; contexts = $contexts }
    businessLayer = [ordered]@{ items = $items; parameters = @(); hierarchies = @(); securityProfiles = @() } }
  $dir = Join-Path $outDir ($name -replace '[\\/:*?"<>|]', '_')
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  $doc | ConvertTo-Json -Depth 12 | Set-Content -Encoding UTF8 (Join-Path $dir "universe.json")
  [ordered]@{ bundle_version = "0.1"; extractor = "tools/sapbo-sl-extractor/unv_extract.ps1 (Designer COM SDK)"
    extracted_at = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ"); universe = $name
    notes = $notes } | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 (Join-Path $dir "manifest.json")
  Write-Host "Wrote $(Join-Path $dir 'universe.json') ($($tables.Count) tables, $($joins.Count) joins, $($items.Count) objects)"
}

$app = New-Object -ComObject Designer.Application
$app.Visible = $false
try { $app.Interactive = $false } catch {}
try {
  if ($File) {
    $app.LoginAs($User, $env:BO_PASSWORD, $true)          # standalone: no CMS needed for a local file
    $u = $app.Universes.Open($File)
    Export-Universe $u $Out; $u.Close()
  } else {
    if (-not ($Cms -and $User -and $env:BO_PASSWORD)) { throw "Needs -Cms, -User and BO_PASSWORD (or -File)." }
    $app.LoginAs($User, $env:BO_PASSWORD, $false, $Cms, $Auth)
    if ($List) {
      foreach ($row in (Import-Csv $List | Where-Object { $_.type -eq "unv" })) {
        $f = "$($row.folder_path)" -replace '^Universes/?', ''        # path below the Universes root folder
        try { $u = $app.Universes.OpenFromEnterprise($f, "$($row.name)", $false)
              Export-Universe $u $Out; $u.Close() }
        catch { Write-Warning "$($row.name): $($_.Exception.Message)" }
      }
    } else {
      $u = $app.Universes.OpenFromEnterprise($Folder, $Universe, $false)
      Export-Universe $u $Out; $u.Close()
    }
  }
} finally {
  $app.Quit()
}
