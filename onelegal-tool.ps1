param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$CliArgs
)
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPy = Join-Path $Root ".venv\Scripts\python.exe"
$CachePy = Join-Path $HOME ".cache\roshi-one-legal-mcp\venv\Scripts\python.exe"
if (Test-Path $VenvPy) { $Py = $VenvPy }
elseif (Test-Path $CachePy) { $Py = $CachePy }
else { $Py = "python" }
$env:PYTHONPATH = $Root
& $Py -m one_legal_mcp.cli @CliArgs
exit $LASTEXITCODE
