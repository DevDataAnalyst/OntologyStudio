@echo off
rem Semantic Layer SDK extract for Ontology Studio. Needs the BO client tools (with the Semantic Layer SDK),
rem a 32-bit JDK 8 and Maven. Set BO_HOME, BO_CMS, BO_USER and BO_PASSWORD first, for example:
rem   set BO_HOME=C:\Program Files (x86)\SAP BusinessObjects\SAP BusinessObjects Enterprise XI 4.0
rem   set BO_CMS=bo-cms.example.com:6400
rem Usage:  extract.bat --list    or    extract.bat "Finance/CNR Finance.unx" C:\sapbo-extracts
rem         extract.bat --security C:\sapbo-extracts   (access rights -> security.csv, BI Platform Java SDK)
rem         extract.bat --crystal  C:\sapbo-extracts   (Crystal Reports definitions -> crystal.json, RAS SDK)
rem For .unv universes run unv_extract.ps1 (Designer COM SDK) instead.
rem Optional: set OS_VOLUME=/Volumes/main/sapbo/extracts to copy the result to Unity Catalog with the Databricks CLI.
setlocal
set PATH=%BO_HOME%\win32_x86;%PATH%
if not exist target\sapbo-sl-extractor-0.1.0.jar call mvn -q clean package
set CP=target\sapbo-sl-extractor-0.1.0.jar;target\lib\*;%BO_HOME%\dataAccess\connectionServer\java\*;%BO_HOME%\SL SDK\java\sl_sdk.jar;%BO_HOME%\java\lib\*
set JAVA=java -Dbusinessobjects.connectivity.directory="%BO_HOME%\dataAccess\connectionServer" -cp "%CP%" ontologystudio.sapbo.SlExtractor
if "%~1"=="--security" goto repo
if "%~1"=="--crystal" goto repo
if "%~1"=="--list" (
  %JAVA% --list
  exit /b %errorlevel%
)
java -Dbusinessobjects.connectivity.directory="%BO_HOME%\dataAccess\connectionServer" -cp "%CP%" ontologystudio.sapbo.SlExtractor --universe "%~1" --out "%~2" --work "%TEMP%\sl-work"
if errorlevel 1 exit /b 1
if not "%OS_VOLUME%"=="" databricks fs cp -r --overwrite %2 dbfs:%OS_VOLUME%
exit /b 0

:repo
java -Dbusinessobjects.connectivity.directory="%BO_HOME%\dataAccess\connectionServer" -cp "%CP%" ontologystudio.sapbo.RepoExtractor %1 --out "%~2"
if errorlevel 1 exit /b 1
if not "%OS_VOLUME%"=="" databricks fs cp -r --overwrite %2 dbfs:%OS_VOLUME%
