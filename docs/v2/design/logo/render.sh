#!/bin/bash
# Render every PNG of the logo pack from the SVG sources (Chrome headless, then Lanczos downscale
# with ImageMagick). Run make_logo.py first. Copy png/ icons into web/public as docs/v2/types/pwa.md says.
set -e
S=$(mktemp -d)
L=$(cd "$(dirname "$0")" && pwd); P=$L/png; mkdir -p $P $S/r
trap 'rm -rf "$S"' EXIT
CH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
render() { # svg out width height
  printf '<!doctype html><style>html,body{margin:0;background:transparent}</style><img src="%s" style="display:block;width:%spx;height:%spx">' "$L/$1" "$3" "$4" > $S/r/p.html
  "$CH" --headless=new --disable-gpu --allow-file-access-from-files --hide-scrollbars --force-device-scale-factor=1 --default-background-color=00000000 --window-size=$3,$4 --screenshot="$2" "file://$S/r/p.html" >/dev/null 2>&1
}
render meelmate-favicon.svg $S/r/fav.png 1024 1024
render meelmate-app-icon.svg $S/r/app.png 1024 1024
render meelmate-app-icon-maskable.svg $S/r/mask.png 1024 1024
render meelmate-mark.svg $P/meelmate-mark-1024.png 1024 1024
render meelmate-mark-dark.svg $P/meelmate-mark-dark-1024.png 1024 1024
for f in meelmate-logo-horizontal meelmate-logo-horizontal-dark meelmate-logo-stacked; do
  read W H < <(grep -o 'viewBox="0 0 [0-9.]* [0-9.]*"' $L/$f.svg | awk -F'[ "]' '{print $4, $5}')
  render $f.svg $P/$f.png 1600 $(python3 -c "print(round(1600*$H/$W))")
done
for s in 16 32 48; do magick $S/r/fav.png -filter Lanczos -resize ${s}x${s} $P/favicon-$s.png; done
magick $P/favicon-16.png $P/favicon-32.png $P/favicon-48.png $P/favicon.ico
magick $S/r/app.png -resize 180x180 $P/apple-touch-icon.png
for s in 192 512; do magick $S/r/app.png -resize ${s}x${s} $P/icon-$s.png; magick $S/r/mask.png -resize ${s}x${s} $P/maskable-$s.png; done
magick $S/r/app.png -background "#F4EEE2" -alpha remove $P/app-store-1024.png
# 16 px tab icon: smooth plate ring + a pixel-drawn M (a smooth M blurs into an H at 16 px).
sed 's|<path d="M9.6[^>]*/>||' $L/meelmate-favicon.svg > $S/r/fav-ring.svg
printf '<!doctype html><style>html,body{margin:0;background:transparent}</style><img src="%s" style="display:block;width:1024px;height:1024px">' "$S/r/fav-ring.svg" > $S/r/p.html
"$CH" --headless=new --disable-gpu --allow-file-access-from-files --hide-scrollbars --force-device-scale-factor=1 --default-background-color=00000000 --window-size=1024,1024 --screenshot="$S/r/fav-ring.png" "file://$S/r/p.html" >/dev/null 2>&1
magick $S/r/fav-ring.png -filter Lanczos -resize 16x16 -fill "#B23A2E" \
  -draw "rectangle 4,4 5,10" -draw "rectangle 10,4 11,10" -draw "point 6,5" -draw "point 9,5" \
  -draw "rectangle 6,6 9,6" -draw "rectangle 7,7 8,7" $P/favicon-16.png
magick $P/favicon-16.png $P/favicon-32.png $P/favicon-48.png $P/favicon.ico
# Preview page screenshot last, so it shows the final 16 px icon.
"$CH" --headless=new --disable-gpu --allow-file-access-from-files --hide-scrollbars --force-device-scale-factor=1 --window-size=1160,1330 --screenshot=$L/preview.png "file://$L/preview.html" >/dev/null 2>&1
