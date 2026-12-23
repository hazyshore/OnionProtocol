package desktop

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func selectorTestCard(choice any) *editorCard {
	card := &editorCard{game: "kk"}
	data, plugins := mpEditorMap(), mpEditorMap()
	data.set("BodyGUID", mpEditorValue(choice))
	plugins.set(modelSelectorGUID, &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(2), data}})
	card.add("KKEx", "3", plugins)
	return card
}
func TestModelSelectorPrecedence(t *testing.T) {
	root := t.TempDir()
	if err := os.Mkdir(filepath.Join(root, "config"), 0700); err != nil {
		t.Fatal(err)
	}
	inv := PluginInventory{Scanned: true, Ready: true, BepInEx: root, Records: []PluginRecord{{Enabled: true, GUID: modelSelectorGUID, Version: "3.12.0"}}}
	cfg := filepath.Join(root, "config", modelSelectorGUID+".cfg")
	if err := os.WriteFile(cfg, []byte("\ufeff[Config]\r\nDefault Female Body = [Female] Test model\nDefault Male Body = Random\n[Other]\nDefault Female Body = Ignore\n"), 0600); err != nil {
		t.Fatal(err)
	}
	card := selectorTestCard("Default.Body.Female")
	if got := selectorChoice(card, inv, "Female"); got.Version != "2" || got.Selection != "Default.Body.Female" || got.Match == "" || got.Plugin != "已启用 3.12.0" {
		t.Fatal(got)
	}
	got := selectorChoice(selectorTestCard(nil), inv, "Female")
	if got.Selection != "[Female] Test model" || got.Source != "游戏默认" {
		t.Fatal(got)
	}
	got = selectorChoice(&editorCard{}, inv, "Male")
	if got.Selection != "Random" || got.Match == "" || got.Package != "" {
		t.Fatal(got)
	}
	if got = selectorChoice(&editorCard{}, PluginInventory{}, "Female"); got != nil {
		t.Fatal(got)
	}
}
func TestModelSelectorRegistry(t *testing.T) {
	r, root, _, _ := modFixture(t)
	app := &App{repository: r}
	ctx := context.Background()
	const manifest = `<manifest><guid>example.bundle</guid><KK_UncensorSelector>
 <body><guid>other</guid><sex>Male</sex><displayName>Sample</displayName></body>
 <body><guid>Example.Model</guid><sex>Female</sex><displayName>Sample</displayName><oo_base><file>chara/test.unity3d</file></oo_base></body>
 <body><guid>bad.link</guid><oo_base><file>missing.unity3d</file></oo_base></body>
 </KK_UncensorSelector></manifest>`
	writeFixtureMod(t, filepath.Join(root, "Demo.zipmod"), manifest, map[string][]byte{"abdata/chara/test.unity3d": []byte("fixture")})
	if _, err := r.build(ctx); err != nil {
		t.Fatal(err)
	}
	check := func(key string) *ModelSelectorInfo {
		return app.modelSelector(ctx, selectorTestCard(key), PluginInventory{}, 1)
	}
	if got := check("example.model"); got == nil || got.Package != "Demo.zipmod" || !strings.Contains(got.Match, "已匹配资源包") {
		t.Fatal(got)
	}
	if got := check("bad.link"); !strings.Contains(got.Match, "缺少") {
		t.Fatal(got)
	}
	if got := check("example.bundle"); got.Package != "" || !strings.Contains(got.Match, "未匹配") {
		t.Fatal(got)
	}
	if got := check("Sample"); got.Package != "" {
		t.Fatal(got)
	}
	if got := check("..\\test"); got.Package != "" {
		t.Fatal(got)
	}
	row := ModRow{Root: root, Path: filepath.Join(root, "Demo.zipmod")}
	stat, _ := os.Stat(row.Path)
	row.Size = stat.Size()
	if s, err := selectorPackage(row, "manifest.xml", "Sample", "Female", true); err != nil || !strings.Contains(s, "已禁用") {
		t.Fatal(s, err)
	}
	row.Enabled = true
	if s, err := selectorPackage(row, "manifest.xml", "Sample", "Female", true); err != nil || !strings.Contains(s, "已匹配资源包") {
		t.Fatal(s, err)
	}
	writeFixtureMod(t, filepath.Join(root, "Other.zipmod"), strings.Replace(manifest, "example.bundle", "second.package", 1), map[string][]byte{"abdata/chara/test.unity3d": []byte("fixture")})
	if _, err := r.build(ctx); err != nil {
		t.Fatal(err)
	}
	if got := check("example.model"); got.Package != "" || !strings.Contains(got.Match, "2 个") {
		t.Fatal(got)
	}
}
