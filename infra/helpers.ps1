# Load after settings.ps1:  . .\infra\helpers.ps1

$AmlRendered = Join-Path $PSScriptRoot 'rendered'

# Windows PowerShell 5.1 strips quotes from inline JSON and adds a byte order mark to
# UTF-8 files. The AWS CLI rejects both, so it always gets a file written this way.
function Save-AmlFile([string]$Name, [string]$Text) {
    New-Item -ItemType Directory -Force $AmlRendered | Out-Null
    $path = Join-Path $AmlRendered $Name
    [IO.File]::WriteAllText($path, $Text, [Text.UTF8Encoding]::new($false))
    "file://$path"
}

# Fills in ${AML_...} from settings.ps1 and returns a file:// path for the AWS CLI.
function Expand-AmlFile([string]$Path) {
    $text = [IO.File]::ReadAllText((Resolve-Path $Path))
    foreach ($name in [regex]::Matches($text, '\$\{(AML_\w+)\}') | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique) {
        $value = [Environment]::GetEnvironmentVariable($name)
        if (-not $value) { throw "$name is not set. Load infra\settings.ps1 first." }
        $text = $text.Replace('${' + $name + '}', $value)
    }
    Save-AmlFile (Split-Path $Path -Leaf) $text
}

# Starts a Glue job with its flags from jobs\<name>.args.json and waits for it to finish.
# Extra arguments go to "aws glue start-job-run", for example --number-of-workers 2.
function Start-AmlJob([string]$Name, [Parameter(ValueFromRemainingArguments)][string[]]$Extra) {
    $job = "$env:AML_PREFIX-$Name"
    $flags = Expand-AmlFile (Join-Path $PSScriptRoot "..\jobs\$Name.args.json")
    $run = aws glue start-job-run --job-name $job --arguments $flags --query JobRunId --output text @Extra
    if ($LASTEXITCODE -ne 0) { throw "$job did not start" }
    Write-Host "$job started, run $run"
    do {
        Start-Sleep -Seconds 15
        $status = aws glue get-job-run --job-name $job --run-id $run --query JobRun --output json | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0) { throw "could not read the status of $job run $run" }
        Write-Host "  $($status.JobRunState) after $($status.ExecutionTime)s"
    } while ($status.JobRunState -in 'STARTING', 'RUNNING', 'STOPPING', 'WAITING')
    if ($status.JobRunState -ne 'SUCCEEDED') { throw "$job $($status.JobRunState): $($status.ErrorMessage)" }
}

# Runs every statement in a .sql file. Athena accepts one statement per call.
# -SaveTo downloads the result of the last statement as CSV.
function Invoke-AmlSql([string]$Path, [string]$SaveTo) {
    $rendered = (Expand-AmlFile $Path) -replace '^file://', ''
    $statements = ([IO.File]::ReadAllText($rendered) -replace '(?m)^\s*--.*$', '') -split ';' | Where-Object { $_.Trim() }
    $number = 0
    foreach ($statement in $statements) {
        $number++
        # Athena refuses to create a table in a folder that still holds files from an earlier run.
        if ($statement -match "external_location\s*=\s*'([^']+)'") {
            aws s3 rm $Matches[1] --recursive --only-show-errors
            if ($LASTEXITCODE -ne 0) { throw "could not clear $($Matches[1])" }
        }
        $file = Save-AmlFile "$([IO.Path]::GetFileNameWithoutExtension($Path)).$number.sql" $statement.Trim()
        $id = aws athena start-query-execution --work-group $env:AML_WORKGROUP --query-execution-context "Database=$env:AML_DATABASE" --query-string $file --query QueryExecutionId --output text
        if ($LASTEXITCODE -ne 0) { throw "statement $number of $Path did not start" }
        do {
            Start-Sleep -Seconds 2
            $query = aws athena get-query-execution --query-execution-id $id --query QueryExecution --output json | ConvertFrom-Json
            if ($LASTEXITCODE -ne 0) { throw "could not read the status of query $id" }
        } while ($query.Status.State -in 'QUEUED', 'RUNNING')
        if ($query.Status.State -ne 'SUCCEEDED') { throw "statement $number of $Path $($query.Status.State): $($query.Status.StateChangeReason)" }
        Write-Host "  $number of $(@($statements).Count) done"
    }
    if ($SaveTo) {
        aws s3 cp $query.ResultConfiguration.OutputLocation $SaveTo --only-show-errors
        if ($LASTEXITCODE -ne 0) { throw "could not download the result to $SaveTo" }
    }
}
