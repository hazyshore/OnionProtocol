package desktop

import (
	"bytes"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

// Diagnostics are a local snapshot. The save destination is always chosen
// in the native dialog and never comes from the card or the web view.
func (a *App) ModelExportDiagnostics(raw string) (bool, error) {
	data, err := formatModelDiagnostics(raw)
	if err != nil {
		return false, err
	}
	<-a.ready
	path, err := a.saveFileDialog(runtime.SaveDialogOptions{
		Title: "导出渲染诊断", DefaultFilename: "OnionProtocol-render.json",
		Filters: []runtime.FileFilter{{DisplayName: "JSON 报告", Pattern: "*.json"}},
	})
	if err != nil || path == "" {
		return false, err
	}
	err = writeModelDiagnostics(path, data)
	return err == nil, err
}

func formatModelDiagnostics(raw string) ([]byte, error) {
	var meta struct {
		Schema string
		Game   string
		Rows   []json.RawMessage
	}
	if len(raw) > 2<<20 || json.Unmarshal([]byte(raw), &meta) != nil || meta.Schema != "onion.preview.v1" ||
		(meta.Game != "kk" && meta.Game != "kks") || len(meta.Rows) == 0 || len(meta.Rows) > 32 {
		return nil, errors.New("诊断数据无效或超过 2 MB，请重新检查")
	}
	var dst bytes.Buffer
	if err := json.Indent(&dst, []byte(raw), "", "  "); err != nil {
		return nil, err
	}
	dst.WriteByte('\n')
	return dst.Bytes(), nil
}
func writeModelDiagnostics(path string, data []byte) error {
	if filepath.Ext(path) == "" {
		path += ".json"
	}
	if !strings.EqualFold(filepath.Ext(path), ".json") {
		return errors.New("诊断报告仅支持 JSON 文件")
	}
	target, err := sharePath(path)
	if err != nil {
		return err
	}
	return writeCompletionExport(target, func(f *os.File) error { _, err := f.Write(data); return err })
}
