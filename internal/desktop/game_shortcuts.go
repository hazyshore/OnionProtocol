package desktop

import (
	"bytes"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"unicode/utf8"
)

type GameShortcut struct {
	File     string  `json:"file"`
	Revision string  `json:"revision"`
	Line     int     `json:"line"`
	Plugin   string  `json:"plugin"`
	Section  string  `json:"section"`
	Name     string  `json:"name"`
	Kind     string  `json:"kind"`
	Value    string  `json:"value"`
	Default  *string `json:"default"`
	Disabled bool    `json:"disabled"`
}

type GameShortcutList struct {
	Rows      []GameShortcut `json:"rows"`
	Skipped   []string       `json:"skipped"`
	Inventory bool           `json:"inventory"`
}

func shortcutRows(file, path string, raw []byte, disabled map[string]bool) []GameShortcut {
	if !bytes.Contains(raw, []byte("# Setting type:")) {
		return nil
	}
	rev := gameRevision(path, raw)
	guid := strings.TrimSuffix(file, filepath.Ext(file))
	plugin := guid
	var rows []GameShortcut
	var section, kind string
	var def *string
	for i, line := range strings.Split(strings.TrimPrefix(string(raw), "\ufeff"), "\n") {
		line = strings.TrimSpace(line)
		switch {
		case strings.HasPrefix(line, "## Settings file was created by plugin "):
			plugin = strings.TrimPrefix(line, "## Settings file was created by plugin ")
			if j := strings.LastIndex(plugin, " v"); j > 0 && j+2 < len(plugin) && plugin[j+2] >= '0' && plugin[j+2] <= '9' {
				plugin = plugin[:j]
			}
		case strings.HasPrefix(line, "## Plugin GUID:"):
			guid = strings.TrimSpace(strings.TrimPrefix(line, "## Plugin GUID:"))
		case strings.HasPrefix(line, "[") && strings.HasSuffix(line, "]"):
			section = line[1 : len(line)-1]
			kind, def = "", nil
		case strings.HasPrefix(line, "# Setting type:"):
			kind, def = strings.TrimSpace(strings.TrimPrefix(line, "# Setting type:")), nil
		case strings.HasPrefix(line, "# Default value:"):
			value := strings.TrimSpace(strings.TrimPrefix(line, "# Default value:"))
			def = &value
		case strings.HasPrefix(line, "#") || line == "":
			continue
		default:
			name, value, ok := strings.Cut(line, "=")
			if ok && (kind == "KeyboardShortcut" || kind == "KeyCode") {
				rows = append(rows, GameShortcut{
					File: file, Revision: rev, Line: i + 1, Plugin: plugin, Section: section,
					Name: strings.TrimSpace(name), Kind: kind, Value: strings.TrimSpace(value),
					Default: def, Disabled: disabled[strings.ToLower(guid)],
				})
			}
			kind, def = "", nil
		}
	}
	return rows
}

func (a *App) GameShortcuts(game string) (GameShortcutList, error) {
	out := GameShortcutList{Rows: []GameShortcut{}, Skipped: []string{}}
	inv := a.PluginInventory(game)
	if !inv.Ready {
		return out, errors.New(inv.Problem)
	}
	dir, err := upgradeTarget(inv.BepInEx, "config", false)
	if err != nil {
		return out, err
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		return out, err
	}
	out.Inventory = inv.Scanned
	disabled := map[string]bool{}
	for _, p := range inv.Records {
		for _, d := range p.Declarations {
			key := strings.ToLower(d.GUID)
			if prior, ok := disabled[key]; !ok || prior {
				disabled[key] = !p.Enabled
			}
		}
	}
	for _, e := range entries {
		if e.IsDir() || !strings.EqualFold(filepath.Ext(e.Name()), ".cfg") {
			continue
		}
		path := filepath.Join(dir, e.Name())
		raw, err := readGameFile(path)
		if err != nil || !utf8.Valid(raw) {
			out.Skipped = append(out.Skipped, e.Name())
			continue
		}
		out.Rows = append(out.Rows, shortcutRows(e.Name(), path, raw, disabled)...)
	}
	return out, nil
}

// BepInEx serializes the primary key first. Only accept Unity KeyCode names.
var shortcutKey = regexp.MustCompile(`^([A-Z]|Alpha[0-9]|F([1-9]|1[0-5])|Keypad([0-9]|Period|Divide|Multiply|Minus|Plus|Enter|Equals)|Mouse[0-6]|Joystick[1-8]?Button[0-9]|Joystick[1-8]?Button1[0-9]|(Left|Right)(Alt|Control|Shift|Windows|Command|Apple)|AltGr|(Up|Down|Left|Right)Arrow|Escape|Tab|Return|Space|Backspace|Delete|Insert|Home|End|PageUp|PageDown|CapsLock|Numlock|ScrollLock|Menu|Print|Pause|Break|SysReq|Help|Clear|BackQuote|Minus|Equals|LeftBracket|RightBracket|Backslash|Semicolon|Quote|Comma|Period|Slash|Exclaim|DoubleQuote|Hash|Dollar|Percent|Ampersand|LeftParen|RightParen|Asterisk|Plus|Colon|Less|Greater|Question|At|Caret|Underscore|LeftCurlyBracket|Pipe|RightCurlyBracket|Tilde)$`)

func shortcutValue(kind, value string) (string, error) {
	if value == "" || value == "None" {
		if kind == "KeyCode" {
			return "None", nil
		}
		return "", nil
	}
	keys := strings.Split(value, "+")
	if kind == "KeyCode" && len(keys) != 1 {
		return "", errors.New("此配置只支持单键")
	}
	seen := map[string]bool{}
	for i, k := range keys {
		k = strings.TrimSpace(k)
		if !shortcutKey.MatchString(k) || seen[k] {
			return "", errors.New("组合中有无效或重复的按键")
		}
		keys[i] = k
		seen[k] = true
	}
	return strings.Join(keys, " + "), nil
}

func (a *App) SaveGameShortcut(game, file, revision string, line int, value string) (err error) {
	_, end, err := a.repository.beginJob("游戏启动台", "保存快捷键", &err)
	if err != nil {
		return err
	}
	defer end()
	inv, err := a.pluginLocation(game)
	if err != nil {
		return err
	}
	if filepath.Base(file) != file || !strings.EqualFold(filepath.Ext(file), ".cfg") {
		return errors.New("无效的配置文件名")
	}
	path, err := upgradeTarget(inv.BepInEx, "config/"+file, false)
	if err != nil {
		return err
	}
	rel, err := modRelative(inv.root, path)
	if err != nil {
		return err
	}
	raw, err := readGameFile(path)
	if err != nil {
		return err
	}
	if !utf8.Valid(raw) || gameRevision(path, raw) != revision {
		return errGameChanged
	}
	for _, row := range shortcutRows(file, path, raw, nil) {
		if row.Line != line {
			continue
		}
		validated, err := shortcutValue(row.Kind, value)
		if err != nil {
			return err
		}
		if validated == row.Value {
			return nil
		}
		lines := strings.Split(string(raw), "\n")
		before, after, _ := strings.Cut(lines[line-1], "=")
		leading := after[:len(after)-len(strings.TrimLeft(after, " \t"))]
		tail := after[len(strings.TrimRight(after, " \t\r")):]
		if len(leading)+len(tail) > len(after) {
			tail = after[len(leading):]
		}
		lines[line-1] = before + "=" + leading + validated + tail
		return replaceGameConfig(inv.root, rel, raw, []byte(strings.Join(lines, "\n")))
	}
	return errGameChanged
}
