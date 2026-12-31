package frontend

import "embed"

//go:embed *.html *.css *.js *.json assets vendor locales
var Files embed.FS
