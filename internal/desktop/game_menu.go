package desktop

import (
	"bytes"
	"crypto/sha256"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"golang.org/x/text/encoding/unicode"
)

type GameDisplay struct {
	Width      int    `json:"width"`
	Height     int    `json:"height"`
	FullScreen bool   `json:"fullScreen"`
	Quality    int    `json:"quality"`
	Display    int    `json:"display"`
	Revision   string `json:"revision"`
}

type GameMenuState struct {
	Root     string                `json:"root"`
	Banner   string                `json:"banner"`
	Targets  map[string]string     `json:"targets"`
	Manuals  map[string]bool       `json:"manuals"`
	Options  map[string]GameOption `json:"options"`
	CanScan  bool                  `json:"canScan"`
	Settings *GameDisplay          `json:"settings"`
	Problem  string                `json:"problem"`
	Busy     string                `json:"busy"`
	Backups  string                `json:"backups"`
}

const gameBackupDir = "OnionProtocol_Backups/Launcher"

func (a *App) menuRoot(game string) (string, error) {
	if game != "kk" && game != "kks" {
		return "", errors.New("请选择 KK 或 KKS")
	}
	g := a.upgradeGame(game)
	if !g.Ready {
		return "", fmt.Errorf("%s 游戏目录未设置或已失效，请从下方选择或手动设置。", strings.ToUpper(game))
	}
	return g.Root, nil
}

func gameTargets(game, root string) map[string]string {
	candidates := map[string][]string{"main": settingsGameExecutables[game], "studio": {"CharaStudio.exe"}, "init": {"InitSetting.exe"}}
	if game == "kk" {
		candidates["vr"] = []string{"KoikatuVR.exe", "Koikatsu Party VR.exe"}
	} else {
		candidates["vr"] = []string{"KoikatsuSunshine_VR.exe"}
		candidates["theater"] = []string{"VRTheater.exe"}
	}
	found := map[string]string{}
	for id, names := range candidates {
		for _, name := range names {
			path, err := upgradeTarget(root, name, false)
			if err != nil {
				continue
			}
			if info, err := os.Lstat(path); err == nil && info.Mode().IsRegular() {
				found[id] = name
				break
			}
		}
	}
	return found
}

func gameWritable(root string) error {
	names := slices.Concat(modGameProcesses, []string{"koikatsusunshine_vr.exe", "vrtheater.exe", "initsetting.exe"})
	return ensureGameProcessesClosed(root, names)
}

// Only expose known game backgrounds. Never accept a file path from the webview.
func gameBanner(game, root string) (string, string) {
	candidates := []string{"UserData/LauncherEN/LauncherBG.png", "BepInEx/LauncherEN/LauncherBG.png"}
	if game == "kks" {
		candidates = append([]string{"DefaultData/bg/bg_ks_01.png"}, candidates...)
	} else {
		candidates = append(candidates, "UserData/bg/abr_01.png")
	}
	for _, relative := range candidates {
		path, err := upgradeTarget(root, relative, false)
		if err != nil {
			continue
		}
		info, err := os.Lstat(path)
		if err != nil || !info.Mode().IsRegular() || info.Size() <= 0 || info.Size() > 16<<20 {
			continue
		}
		version := gameRevision(path, []byte(fmt.Sprint(info.ModTime().UnixNano(), info.Size())))
		return path, "/launcher/banner/" + game + "?v=" + version
	}
	return "", ""
}

func (a *App) serveGameBanner(w http.ResponseWriter, r *http.Request) {
	game := strings.TrimPrefix(r.URL.Path, "/launcher/banner/")
	root, err := a.menuRoot(game)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	path, url := gameBanner(game, root)
	if path == "" || url != r.URL.RequestURI() {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Content-Type", "image/png")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Cache-Control", "private, max-age=3600")
	http.ServeFile(w, r, path)
}

func (a *App) GameMenu(game string) (GameMenuState, error) {
	root, err := a.menuRoot(game)
	if err != nil {
		return GameMenuState{}, err
	}
	menu := GameMenuState{Root: root, Targets: gameTargets(game, root)}
	menu.Manuals = make(map[string]bool)
	language := a.SettingsActiveLanguage()
	for id := range gameManualDirs {
		if gameManual(root, id, language) != "" {
			menu.Manuals[id] = true
		}
	}
	menu.Options, menu.CanScan = gameOptions(a.PluginInventory(game))
	_, menu.Banner = gameBanner(game, root)
	if err := gameWritable(root); err != nil {
		menu.Busy = err.Error()
	}
	if path, err := upgradeTarget(root, gameBackupDir, true); err == nil {
		if info, err := os.Stat(path); err == nil && info.IsDir() {
			menu.Backups = path
		}
	}
	_, _, settings, err := readGameDisplay(root)
	if err != nil {
		menu.Problem = "无法读取 UserData/setup.xml，请先打开原启动器保存一次设置。" + err.Error()
	} else {
		menu.Settings = &settings
	}
	return menu, nil
}

func (a *App) LaunchGame(game, expectedRoot, target string) (err error) {
	_, end, err := a.repository.beginJob("游戏启动台", "启动游戏", &err)
	if err != nil {
		return err
	}
	defer end()
	root, err := a.menuRoot(game)
	if err != nil {
		return err
	}
	if root != expectedRoot {
		return errors.New("游戏目录已改变，请重新读取")
	}
	name := gameTargets(game, root)[target]
	if name == "" {
		return errors.New("未找到对应的启动程序，请检查游戏目录")
	}
	if err = ensureGameProcessesClosed(root, []string{strings.ToLower(name)}); err != nil {
		return err
	}
	cmd := exec.Command(filepath.Join(root, name))
	cmd.Dir = root
	if target == "main" || target == "studio" {
		if _, _, d, e := readGameDisplay(root); e == nil {
			// Unity uses one-based monitor indices. Do not change global PlayerPrefs.
			cmd.Args = append(cmd.Args, "-screen-width", strconv.Itoa(d.Width), "-screen-height", strconv.Itoa(d.Height), "-screen-fullscreen", map[bool]string{true: "1", false: "0"}[d.FullScreen], "-monitor", strconv.Itoa(d.Display+1))
		}
	}
	if err = cmd.Start(); err != nil {
		return err
	}
	go cmd.Wait()
	return nil
}

func readGameFile(path string) ([]byte, error) {
	info, err := os.Lstat(path)
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() || info.Size() > 4<<20 {
		return nil, errors.New("配置不是普通文件或超过 4 MB")
	}
	return os.ReadFile(path)
}

func gameRevision(path string, raw []byte) string {
	return fmt.Sprintf("%x", sha256.Sum256(append([]byte(path+"\x00"), raw...)))
}

// Keep the original encoding, declaration, whitespace and unrelated XML fields.
type gameXML struct {
	text  string
	utf16 bool
	spans map[string][2]int
}

func parseDisplay(raw []byte) (gameXML, GameDisplay, error) {
	doc := gameXML{utf16: bytes.HasPrefix(raw, []byte{0xff, 0xfe}), spans: map[string][2]int{}}
	var d GameDisplay
	invalid := errors.New("显示配置格式不正确")
	if doc.utf16 {
		decoded, err := unicode.UTF16(unicode.LittleEndian, unicode.ExpectBOM).NewDecoder().Bytes(raw)
		if err != nil {
			return doc, d, err
		}
		raw = decoded
	}
	if !utf8.Valid(raw) {
		return doc, d, invalid
	}
	doc.text = string(raw)
	dec := xml.NewDecoder(strings.NewReader(doc.text))
	dec.CharsetReader = func(label string, r io.Reader) (io.Reader, error) {
		if doc.utf16 && strings.EqualFold(label, "utf-16") {
			return r, nil
		}
		return nil, invalid
	}
	depth := 0
	seen := false
	var key string
	fields := map[string]string{}
	for {
		start := int(dec.InputOffset())
		token, err := dec.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return doc, d, err
		}
		switch t := token.(type) {
		case xml.StartElement:
			depth++
			if depth == 1 {
				if seen || t.Name.Local != "Setting" {
					return doc, d, invalid
				}
				seen = true
			}
			if depth == 2 {
				key = t.Name.Local
				if !slices.Contains([]string{"Size", "Width", "Height", "Quality", "FullScreen", "Display"}, key) {
					key = ""
				}
			} else if key != "" {
				return doc, d, invalid
			}
		case xml.CharData:
			if depth == 2 && key != "" {
				if _, ok := fields[key]; ok {
					return doc, d, invalid
				}
				fields[key] = strings.TrimSpace(string(t))
				doc.spans[key] = [2]int{start, int(dec.InputOffset())}
			}
		case xml.EndElement:
			if depth == 2 {
				key = ""
			}
			depth--
		}
	}
	for name, ptr := range map[string]*int{"Width": &d.Width, "Height": &d.Height, "Quality": &d.Quality, "Display": &d.Display} {
		n, err := strconv.Atoi(fields[name])
		if err != nil {
			return doc, d, invalid
		}
		*ptr = n
	}
	var err error
	d.FullScreen, err = strconv.ParseBool(fields["FullScreen"])
	if err != nil || !d.valid() {
		return doc, d, invalid
	}
	return doc, d, nil
}

func (d GameDisplay) valid() bool {
	return d.Width >= 640 && d.Width <= 16384 && d.Height >= 360 && d.Height <= 16384 && d.Quality >= 0 && d.Quality <= 2 && d.Display >= 0 && d.Display < 64
}

func readGameDisplay(root string) (gameXML, []byte, GameDisplay, error) {
	path, err := upgradeTarget(root, "UserData/setup.xml", false)
	if err != nil {
		return gameXML{}, nil, GameDisplay{}, err
	}
	raw, err := readGameFile(path)
	if err != nil {
		return gameXML{}, nil, GameDisplay{}, err
	}
	doc, d, err := parseDisplay(raw)
	d.Revision = gameRevision(path, raw)
	return doc, raw, d, err
}

func (doc gameXML) render(d GameDisplay) ([]byte, error) {
	x, y := d.Width, d.Height
	for y != 0 {
		x, y = y, x%y
	}
	fields := map[string]string{
		"Size":  fmt.Sprintf("%d x %d (%d : %d)", d.Width, d.Height, d.Width/x, d.Height/x),
		"Width": strconv.Itoa(d.Width), "Height": strconv.Itoa(d.Height), "Quality": strconv.Itoa(d.Quality),
		"Display": strconv.Itoa(d.Display), "FullScreen": strconv.FormatBool(d.FullScreen),
	}
	var keys []string
	for k := range doc.spans {
		keys = append(keys, k)
	}
	slices.SortFunc(keys, func(a, b string) int { return doc.spans[b][0] - doc.spans[a][0] })
	for _, key := range keys {
		s := doc.spans[key]
		doc.text = doc.text[:s[0]] + fields[key] + doc.text[s[1]:]
	}
	if doc.utf16 {
		return unicode.UTF16(unicode.LittleEndian, unicode.UseBOM).NewEncoder().Bytes([]byte(doc.text))
	}
	return []byte(doc.text), nil
}

var errGameChanged = errors.New("配置已被其他程序修改，请重新读取后再编辑")

func (a *App) SaveGameDisplay(game string, d GameDisplay) (err error) {
	_, end, err := a.repository.beginJob("游戏启动台", "保存显示设置", &err)
	if err != nil {
		return err
	}
	defer end()
	root, err := a.menuRoot(game)
	if err != nil {
		return err
	}
	doc, raw, prior, err := readGameDisplay(root)
	if err != nil {
		return err
	}
	if prior.Revision != d.Revision {
		return errGameChanged
	}
	if !d.valid() {
		return errors.New("请检查分辨率、显示器和画质")
	}
	if prior == d {
		return nil
	}
	data, err := doc.render(d)
	if err != nil {
		return err
	}
	return replaceGameConfig(root, "UserData/setup.xml", raw, data)
}

func backupGameConfig(root, path string, old []byte) error {
	backup, err := upgradeTarget(root, gameBackupDir+"/"+time.Now().Format("20060102-150405.000000000")+"/"+filepath.Base(path), true)
	if err != nil {
		return err
	}
	if err = os.MkdirAll(filepath.Dir(backup), 0700); err != nil {
		return err
	}
	if err = shareWriteNew(backup, func(f *os.File) error { _, err := f.Write(old); return err }); err != nil {
		return fmt.Errorf("备份失败：%w", err)
	}
	return nil
}

func replaceGameConfig(root, relative string, old, next []byte) error {
	if err := gameWritable(root); err != nil {
		return err
	}
	path, err := upgradeTarget(root, relative, false)
	if err != nil {
		return err
	}
	if err = backupGameConfig(root, path, old); err != nil {
		return err
	}
	temp, err := os.CreateTemp(filepath.Dir(path), ".onion-game-*")
	if err != nil {
		return err
	}
	defer os.Remove(temp.Name())
	_, err = temp.Write(next)
	if err == nil {
		err = temp.Sync()
	}
	if err = errors.Join(err, temp.Close()); err != nil {
		return err
	}
	current, err := readGameFile(path)
	if err != nil {
		return err
	}
	if !bytes.Equal(current, old) {
		return errGameChanged
	}
	return os.Rename(temp.Name(), path)
}
