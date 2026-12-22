param(
    [Parameter(Position = 0)]
    [ValidateSet("install", "lint", "format", "test", "up", "down", "status")]
    [string]$Task = "test"
)

switch ($Task) {
    "install" { uv sync --extra dev }
    "lint"    { uv run ruff check .; if ($LASTEXITCODE -eq 0) { uv run ruff format --check . } }
    "format"  { uv run ruff format .; if ($LASTEXITCODE -eq 0) { uv run ruff check --fix . } }
    "test"    { uv run pytest -m "not network and not docker" }
    "up"      { docker compose up -d --wait }
    "down"    { docker compose down }
    "status"  { docker compose ps }
}
exit $LASTEXITCODE
