package frontend

import "embed"

//go:embed *.html *.css *.js *.json assets vendor locales themes
var Files embed.FS
