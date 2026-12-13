@echo off
rem AGE installer for Windows. Run from the folder the approved zip was unzipped into:
rem   install.cmd <zip> <zip_sha256> <manifest_sha256> <source_commit>
py -3 -I -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1
if not errorlevel 1 goto usepy
python -I -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1
if not errorlevel 1 goto usepython
echo AGE install refused: Python 3.9 or newer not found as "py -3" or "python" 1>&2
exit /b 1
:usepy
py -3 -I "%~dp0age.py" install %*
exit /b %errorlevel%
:usepython
python -I "%~dp0age.py" install %*
exit /b %errorlevel%
