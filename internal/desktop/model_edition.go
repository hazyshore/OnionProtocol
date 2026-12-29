package desktop

import (
	"fmt"
	"maps"
	"slices"
	"strings"
)

type previewDirectoryError struct {
	source string
	roots  []GameInstall
}

func (e *previewDirectoryError) Error() string {
	if len(e.roots) == 0 {
		return "请配置 KK 或 KKS 游戏目录，任一版本即可。"
	}
	var messages []string
	for _, r := range e.roots {
		messages = append(messages, strings.ToUpper(r.Game)+" · "+r.Problem)
	}
	return strings.Join(messages, "。")
}

// Only the preview may borrow another installation. Neither the stored
// game paths nor the edition used by the editor are changed.
func (a *App) previewInstallation(source string) (game, root string, err error) {
	other := "kks"
	if source == "kks" {
		other = "kk"
	} else if source != "kk" {
		return "", "", fmt.Errorf("只支持 KK / KKS 角色卡")
	}
	root = a.repository.configuredPath(source + "_root")
	err = a.checkSoftwareGameRoot(source, root)
	if err == nil {
		return source, root, nil
	}
	alternate := a.repository.configuredPath(other + "_root")
	if altErr := a.checkSoftwareGameRoot(other, alternate); altErr != nil {
		failure := &previewDirectoryError{source: source, roots: []GameInstall{}}
		if root != "" {
			failure.roots = append(failure.roots, GameInstall{Game: source, Path: root, Problem: err.Error()})
		}
		if alternate != "" {
			failure.roots = append(failure.roots, GameInstall{Game: other, Path: alternate, Problem: altErr.Error()})
		}
		return "", "", failure
	}
	return other, alternate, nil
}

// Only substitute a confirmed missing custom head after checking the
// target game and the external repositories. Keep the original slot and
// GUID for diagnostics, editing, and intentionally headless characters.
func previewStockHead(character modelFields) (modelFields, string) {
	pieces, _ := character["pieces"].([]modelFields)
	for i, part := range pieces {
		guid, _ := part["guid"].(string)
		if part["role"] != "head" || part["missingZipmod"] != true || guid == "" || strings.EqualFold(guid, "deathweasel.nohead") {
			continue
		}
		face, _ := character["face"].(modelFields)
		if face == nil {
			break
		}
		face = maps.Clone(face)
		face["headId"] = 0
		parts := slices.Clone(pieces)
		parts[i] = modelFields{"role": "head", "categoryNo": 100, "index": 0, "slot": 0, "fields": face}
		request := maps.Clone(character)
		request["pieces"], request["face"] = parts, face
		return request, guid
	}
	return character, ""
}
