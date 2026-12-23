package desktop

import (
	"encoding/hex"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

func selectedPreviewRuntime(build string) string {
	root := filepath.Join(build, "unity-preview")
	raw, err := os.ReadFile(filepath.Join(root, "active-runtime.txt"))
	if errors.Is(err, os.ErrNotExist) {
		return root
	}
	if err != nil || len(raw) > 68 {
		return ""
	}
	id := strings.TrimSpace(string(raw))
	if len(id) != 64 {
		return ""
	}
	if _, err := hex.DecodeString(id); err != nil {
		return ""
	}
	dir := filepath.Join(build, "unity-preview-"+id)
	if !regularPreviewFile(filepath.Join(dir, "OnionBindings", "OnionBindings.exe")) || !regularPreviewFile(filepath.Join(dir, "native", "Player", "OnionPreview.exe")) {
		return ""
	}
	return dir
}

func regularPreviewFile(path string) bool {
	st, err := os.Stat(path)
	return err == nil && st.Mode().IsRegular()
}

// A packaged viewer must never switch to another installation's scripts
// when an update leaves its renderer incomplete. Development builds use
// the original source layout if there is no packaged renderer directory.
func bundledRenderer(base string) bool {
	if base == "" {
		return false
	}
	for _, name := range []string{"renderer", "files.json"} {
		if _, err := os.Stat(filepath.Join(base, name)); !errors.Is(err, os.ErrNotExist) {
			return true
		}
	}
	return false
}

func sceneTools(base string) (node, script string, err error) {
	if bundledRenderer(base) {
		dir := filepath.Join(base, "renderer")
		node = filepath.Join(dir, "node.exe")
		script = filepath.Join(dir, "tools", "unity_preview", "prepare.mjs")
		for _, path := range []string{node, script, filepath.Join(dir, "package.json")} {
			if info, e := os.Stat(path); e != nil || !info.Mode().IsRegular() {
				return "", "", errors.New("角色预览运行组件不完整，请重新安装预览组件")
			}
		}
		return node, script, nil
	}
	node, err = exec.LookPath("node.exe")
	if err != nil {
		return "", "", err
	}
	script = filepath.Join(base, "..", "..", "tools", "unity_preview", "prepare.mjs")
	_, err = os.Stat(script)
	return
}

func motionTools(base string) (string, []string, error) {
	if bundledRenderer(base) {
		helper := filepath.Join(base, "OnionBindings", "OnionBindings.exe")
		if st, e := os.Stat(helper); e != nil || !st.Mode().IsRegular() {
			return "", nil, errors.New("动作读取组件不完整，请重新安装预览组件")
		}
		return helper, []string{"--motion"}, nil
	}
	script := motionReaderPath()
	if script == "" {
		return "", nil, errors.New("找不到动作读取组件 motion_reader.py")
	}
	python, err := exec.LookPath("python.exe")
	if err != nil {
		return "", nil, errors.New("请安装 Python 3 和 UnityPy 后重试")
	}
	return python, []string{"-I", script}, nil
}
