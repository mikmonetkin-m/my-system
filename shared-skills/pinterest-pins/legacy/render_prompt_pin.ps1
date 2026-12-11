param(
    [Parameter(Mandatory=$true)][string]$Source,
    [Parameter(Mandatory=$true)][string]$Output,
    [string]$Title = 'Промпт',
    [Parameter(Mandatory=$true)][string]$Prompt,
    [string]$CTA = 'СОХРАНИ ПРОМПТ'
)
Add-Type -AssemblyName System.Drawing
function Add-RoundedPath([single]$x, [single]$y, [single]$w, [single]$h, [single]$radius) {
    $p = [System.Drawing.Drawing2D.GraphicsPath]::new(); $d = $radius * 2
    $p.AddArc($x, $y, $d, $d, 180, 90); $p.AddArc($x + $w - $d, $y, $d, $d, 270, 90)
    $p.AddArc($x + $w - $d, $y + $h - $d, $d, $d, 0, 90); $p.AddArc($x, $y + $h - $d, $d, $d, 90, 90)
    $p.CloseFigure(); return $p
}
function Draw-OutlinedText([System.Drawing.Graphics]$g, [string]$text, [System.Drawing.Font]$font, [single]$x, [single]$y, [System.Drawing.SolidBrush]$fill, [System.Drawing.SolidBrush]$outline) {
    $g.DrawString($text, $font, $outline, $x + 1.6, $y + 1.6)
    $g.DrawString($text, $font, $fill, $x, $y)
}
function Wrap-Text([System.Drawing.Graphics]$g, [string]$text, [System.Drawing.Font]$font, [single]$maxWidth) {
    $words = $text.Split(' '); $lines = [System.Collections.Generic.List[string]]::new(); $line = ''
    foreach ($word in $words) {
        $test = if ($line) { "$line $word" } else { $word }
        if ($line -and $g.MeasureString($test, $font).Width -gt $maxWidth) { $lines.Add($line); $line = $word } else { $line = $test }
    }
    if ($line) { $lines.Add($line) }
    return ,$lines.ToArray()
}
$img = [System.Drawing.Image]::FromFile((Resolve-Path $Source))
$bmp = [System.Drawing.Bitmap]::new($img.Width, $img.Height, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$g = [System.Drawing.Graphics]::FromImage($bmp); $g.DrawImage($img, 0, 0, $img.Width, $img.Height)
$g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
$titleFont = [System.Drawing.Font]::new('Segoe UI', 36, [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Pixel)
$bodyFont = [System.Drawing.Font]::new('Segoe UI', 17, [System.Drawing.FontStyle]::Regular, [System.Drawing.GraphicsUnit]::Pixel)
$ctaFont = [System.Drawing.Font]::new('Segoe UI', 19, [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Pixel)
$light = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(252, 250, 248, 242))
$darkOutline = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(220, 16, 18, 20))
$lines = Wrap-Text $g $Prompt $bodyFont 468
$marginRight = [single]40; $x = [single]($img.Width - $marginRight - 468)
$ctaW = [single]230; $ctaH = [single]52; $ctaX = [single]($img.Width - $marginRight - $ctaW); $ctaY = [single]($img.Height - 36 - $ctaH)
$lineH = [single]20; $bodyTop = [single]($ctaY - 22 - ($lines.Count * $lineH))
$titleY = [single]($bodyTop - 54)
Draw-OutlinedText $g $Title $titleFont $x $titleY $light $darkOutline
$y = $bodyTop
foreach ($line in $lines) { Draw-OutlinedText $g $line $bodyFont $x $y $light $darkOutline; $y += $lineH }
$buttonFill = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(48, 15, 17, 19))
$buttonPath = Add-RoundedPath $ctaX $ctaY $ctaW $ctaH 24
$g.FillPath($buttonFill, $buttonPath)
$shadowPen = [System.Drawing.Pen]::new([System.Drawing.Color]::FromArgb(170, 16, 18, 20), 4); $g.DrawPath($shadowPen, $buttonPath)
$borderPen = [System.Drawing.Pen]::new([System.Drawing.Color]::FromArgb(245, 250, 248, 242), 2); $g.DrawPath($borderPen, $buttonPath)
$ctaSize = $g.MeasureString($CTA, $ctaFont)
$ctaTextX = [single]($ctaX + ($ctaW - $ctaSize.Width)/2); $ctaTextY = [single]($ctaY + ($ctaH - $ctaSize.Height)/2 - 1)
Draw-OutlinedText $g $CTA $ctaFont $ctaTextX $ctaTextY $light $darkOutline
$bmp.Save($Output, [System.Drawing.Imaging.ImageFormat]::Png)
[pscustomobject]@{Output=(Resolve-Path $Output).Path; Width=$img.Width; Height=$img.Height; PromptLines=$lines.Count; Title=$Title}
$buttonPath.Dispose(); $shadowPen.Dispose(); $borderPen.Dispose(); $buttonFill.Dispose(); $darkOutline.Dispose(); $light.Dispose()
$g.Dispose(); $bmp.Dispose(); $img.Dispose(); $titleFont.Dispose(); $bodyFont.Dispose(); $ctaFont.Dispose()


