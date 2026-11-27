package desktop

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

const archiveSevenZipMinimum = "25.00"
const archiveWinRARMinimum = "7.00"

func (a *App) archiveConfiguredTools() map[string]string {
	if a.software.file != "" {
		prefs, _ := a.software.preferences()
		return prefs.Tools
	}
	return a.archive.legacyTools()
}

func (a *App) archiveToolPaths() (sevenzip, winrar string) {
	tools := a.archiveConfiguredTools()
	return a.archiveSevenZipPath(tools), chooseCompressionTool("WinRAR.exe", "WinRAR", archiveWinRARMinimum, tools["winrar"], nil)
}

func (a *App) archiveSevenZipPath(tools map[string]string) string {
	if a.archive.tool != "" {
		return a.archive.tool
	}
	manual := tools["sevenzip"]
	if a.software.file == "" {
		manual = upgradeFirst(manual, tools["7zip"])
	}
	var prior []string
	if a.repository != nil {
		var legacy map[string]any
		_ = readUpgradeLegacySettings(a.repository, &legacy)
		for _, key := range []string{"7zip_path", "mod_upgrade_7zip_path"} {
			value, _ := legacy[key].(string)
			prior = append(prior, strings.TrimSpace(value), modConfigString(a.repository.legacy, key))
		}
	}
	return chooseCompressionTool("7z.exe", "7-Zip", archiveSevenZipMinimum, manual, prior)
}

func chooseCompressionTool(executable, product, minimum, configured string, prior []string) string {
	automatic := func() string { return findCompressionTool(executable, product, prior) }
	if !validSoftwareTool(configured, executable) {
		return automatic()
	}
	if compressionToolHealthy(compressionToolVersion(configured), minimum) {
		return configured
	}
	if alternative := automatic(); alternative != "" && !sameModPath(configured, alternative) && compressionToolHealthy(compressionToolVersion(alternative), minimum) {
		return alternative
	}
	return configured
}

func compressionToolHealthy(version, minimum string) bool {
	actual, ok := parseAboutVersion(version)
	threshold, valid := parseAboutVersion(minimum)
	return ok && valid && compareAboutVersion(actual, threshold) >= 0
}

func findCompressionTool(executable, product string, prior []string) string {
	folders := []string{product}
	if executable == "7z.exe" {
		folders = append(folders, "7zip", "7z")
	}
	var candidates []string
	if exe, err := os.Executable(); err == nil {
		base := filepath.Dir(exe)
		for _, dir := range []string{base, filepath.Join(base, "tools"), filepath.Join(base, "bin")} {
			candidates = append(candidates, filepath.Join(dir, executable))
			for _, folder := range folders {
				candidates = append(candidates, filepath.Join(dir, folder, executable))
			}
		}
		vendorDir := map[string]string{"7z.exe": "7zip", "WinRAR.exe": "winrar"}[executable]
		if vendorDir != "" {
			for depth := 0; depth < 5; depth++ {
				candidates = append(candidates, filepath.Join(base, "third_party", vendorDir, executable))
				parent := filepath.Dir(base)
				if parent == base {
					break
				}
				base = parent
			}
		}
	}
	for _, file := range prior {
		if info, err := os.Stat(file); err == nil && info.IsDir() {
			file = filepath.Join(file, executable)
		}
		candidates = append(candidates, file)
	}
	if local := os.Getenv("LOCALAPPDATA"); filepath.IsAbs(local) {
		base := filepath.Join(local, "Programs", "OnionProtocol", "tools")
		for _, folder := range folders {
			candidates = append(candidates, filepath.Join(base, folder, executable))
		}
	}
	if wd, err := os.Getwd(); err == nil && executable == "7z.exe" {
		candidates = append(candidates, filepath.Join(wd, "third_party", "7zip", executable), filepath.Join(wd, "..", "third_party", "7zip", executable))
	}
	if found, err := exec.LookPath(executable); err == nil {
		candidates = append(candidates, found)
	}
	for _, base := range []string{os.Getenv("ProgramFiles"), os.Getenv("ProgramFiles(x86)")} {
		if filepath.IsAbs(base) {
			candidates = append(candidates, filepath.Join(base, product, executable))
		}
	}
	for _, path := range candidates {
		if validSoftwareTool(path, executable) {
			return filepath.Clean(path)
		}
	}
	return findCompressionToolOnExtraDrives(executable, product, folders)
}

func findCompressionToolOnExtraDrives(executable, product string, folders []string) string {
	parents := []string{"Program Files", "Program Files (x86)", "Program Files (x64)", "Software", "Softwares", "Tools", "Apps"}
	for _, drive := range []string{`D:\`, `E:\`, `F:\`} {
		for _, dir := range append([]string{filepath.Join("Program Files", product), filepath.Join("Program Files (x86)", product)}, folders...) {
			if path := filepath.Join(drive, dir, executable); validSoftwareTool(path, executable) {
				return path
			}
		}
		for _, dir := range parents {
			parent := filepath.Join(drive, dir)
			entries, _ := os.ReadDir(parent)
			for _, entry := range entries {
				name := strings.ToLower(entry.Name())
				if entry.IsDir() && (strings.Contains(name, "winrar") || strings.Contains(name, "7-zip") || strings.Contains(name, "7zip")) {
					if path := filepath.Join(parent, entry.Name(), executable); validSoftwareTool(path, executable) {
						return path
					}
				}
			}
		}
	}
	return ""
}
