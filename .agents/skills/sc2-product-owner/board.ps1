param([string]$Directory = (Join-Path $env:LOCALAPPDATA 'SC2Companion/product-owner'))
$ErrorActionPreference = 'Stop'
[void][IO.Directory]::CreateDirectory($Directory)
$data = Join-Path $Directory 'board.json'
if (!(Test-Path -LiteralPath $data)) {
    New-Item -Path $data -ItemType File -Value '[]' | Out-Null
}
$raw = Get-Content -LiteralPath $data -Raw -Encoding UTF8
if ($raw -notmatch '^\s*\[') { throw 'Expected a JSON array of cards.' }
$cards = @((ConvertFrom-Json -InputObject $raw) | ForEach-Object { $_ })
$states = 'Backlog','Ready','Working','Blocked','Review','Done'
$ids = @{}
foreach ($card in $cards) {
    if (!$card.id -or !$card.title -or $card.state -notin $states -or $ids.ContainsKey($card.id)) {
        throw "Invalid or duplicate card $($card.id)"
    }
    $ids[$card.id] = $true
}
function ConvertTo-BoardText([string]$Value) { [Net.WebUtility]::HtmlEncode($Value) }
$lanes = foreach ($state in $states) {
    $items = @($cards | Where-Object { $_.state -eq $state })
    $rows = foreach ($item in $items) {
        "<article><small>$(ConvertTo-BoardText $item.id) &middot; $(ConvertTo-BoardText $item.owner)</small><b>$(ConvertTo-BoardText $item.title)</b>$(ConvertTo-BoardText $item.note)</article>"
    }
    "<section><header>$state<span>$($items.Count)</span></header>$($rows -join '')</section>"
}
$output = Join-Path $Directory 'board.html'
@"
<!doctype html><html lang="en"><meta charset="utf-8"><title>SC2 Companion</title>
<style>
body{margin:0;font:14px/1.45 var(--font-sans,system-ui);color:var(--foreground,#20242b)}
main{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
section{padding:16px;border-radius:var(--radius,10px);background:var(--secondary,#f2f4f7);overflow-wrap:anywhere}
header{display:flex;align-items:center;gap:7px;font-weight:600}
header:before{content:'';width:8px;height:8px;border-radius:50%;background:var(--muted-foreground,#737b88)}
section:nth-child(2) header:before{background:var(--chart-4,#9874cc)}
section:nth-child(3) header:before{background:var(--info,#3288dd)}
section:nth-child(4) header:before{background:var(--destructive,#cf4949)}
section:nth-child(5) header:before{background:var(--warning,#d99525)}
section:last-child header:before{background:var(--success,#229166)}
span{margin-left:auto;font-variant-numeric:tabular-nums}
article{border-top:1px solid var(--border,#ccd2d9);margin-top:12px;padding-top:10px;font-size:13px}
small,footer{color:var(--muted-foreground,#626977)}b{display:block;margin:4px 0}
footer{margin-top:10px;font-size:12px}
@media(max-width:540px){main{grid-template-columns:repeat(2,minmax(0,1fr))}}
</style><body><main>$($lanes -join '')</main>
<footer>SC2 Companion &middot; $($cards.Count) cards &middot; Snapshot $(Get-Date -Format 'yyyy-MM-dd HH:mm')</footer></body></html>
"@ | Set-Content -LiteralPath $output -Encoding UTF8
$output
