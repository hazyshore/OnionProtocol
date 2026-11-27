package frontend

import "embed"

//go:embed *.html *.css *.js *.json assets vendor
var Files embed.FS
