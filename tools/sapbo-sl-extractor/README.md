# Semantic Layer SDK extractor

The BO REST API gives the Business Layer outline and the Web Intelligence documents, but not the Data Foundation
(tables, joins, cardinalities, contexts, aliases, derived tables) and often not the SQL behind each object. This
small Java tool gets those through the SAP BO **Semantic Layer Java SDK** and writes them as `universe.json` in the
[extract bundle](../../docs/sapbo/extract-bundle.md) format. Ontology Studio's **BO server (live, no upload)** option
reads that file from a Unity Catalog Volume (or a folder) and merges it with what it pulled over REST.

It is adapted from [starschema/business-objects-universe-extractor](https://github.com/starschema/business-objects-universe-extractor)
(MIT, see `LICENSE-starschema`): same logon, `retrieveUniverse`, `.blx`/`.dfx` loading and recursive Business
Layer walk, extended to write the Data Foundation and object SQL. SDK methods that changed names between releases
are called by reflection, so one build runs on BI 4.1 to 4.3.

## Needs

- Windows with the **SAP BO client tools** and the *Semantic Layer SDK* developer component (not selected by default
  in the installer), a 32-bit JDK 8 and Maven. This is the same machine where IDT runs.
- A BO account that can retrieve the universe (Retrieve universe right).

## Run

```bat
set BO_HOME=C:\Program Files (x86)\SAP BusinessObjects\SAP BusinessObjects Enterprise XI 4.0
set BO_CMS=bo-cms.example.com:6400
set BO_USER=svc_ossie
set BO_PASSWORD=********
extract.bat --list                                   :: universes in the CMS (folder/name.unx)
extract.bat "Finance/CNR Finance.unx" C:\sapbo-extracts
```

It writes `C:\sapbo-extracts\CNR Finance\universe.json` and `manifest.json`. Set `OS_VOLUME` to copy them to a
Volume with the Databricks CLI, e.g. `set OS_VOLUME=/Volumes/main/sapbo/extracts`; schedule `extract.bat` with Task
Scheduler to keep it fresh. In the app, put `/Volumes/main/sapbo/extracts` in *Semantic Layer SDK extract* (or set
`BO_SDK_EXTRACT` in `app.yaml`): the app reads `<folder>/<universe>/universe.json`.

The original Starschema tool's JSON output (folder tree with object names and ids) is also accepted, but it has no
SQL or Data Foundation, so it adds little to the REST extract.

## Status

Compiled against stand-in SDK interfaces only. Not yet run against a real BO 4.x CMS: check the first output
(`manifest.json` lists any SDK call that failed under `notes`).
