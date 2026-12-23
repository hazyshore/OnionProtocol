package desktop

import (
	"os"
	"path/filepath"
	"testing"
)

func TestColorCorrectorDefaults(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, "BepInEx", "config")
	if err := os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct{ enabled, gain string }{{"false", "1.8"}, {"true", "NaN"}, {"true", "3"}, {"true", "1.8"}} {
		body := "\uFEFF[Post Processing Settings]\r\nEnable saturation filter = false\nBloom strength = " + tc.gain +
			"\nEnable bloom strength override = " + tc.enabled + "\n[Other]\nBloom strength = 0"
		if err := os.WriteFile(filepath.Join(dir, "com.bepis.bepinex.colorcorrector.cfg"), []byte(body), 0600); err != nil {
			t.Fatal(err)
		}
		var settings ModelGraphics
		settings.readColorCorrector(root)
		want := tc.enabled == "true" && tc.gain == "1.8"
		if settings.Grade == nil || *settings.Grade || (settings.BloomGain != nil) != want || want && *settings.BloomGain != 1.8 {
			t.Fatalf("unexpected defaults for %v", tc)
		}
	}
}

func TestKKSColorCorrectorProfile(t *testing.T) {
	root := t.TempDir()
	for path, data := range map[string]string{
		"UserData/config/system.xml":                          "<System><Graphic><Bloom>True</Bloom></Graphic></System>",
		"BepInEx/config/com.bepis.bepinex.colorcorrector.cfg": "[Post Processing Settings]\nEnable saturation filter = false\nEnable bloom strength override = true\nBloom strength = 0.45",
	} {
		name := filepath.Join(root, path)
		if err := os.MkdirAll(filepath.Dir(name), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(name, []byte(data), 0600); err != nil {
			t.Fatal(err)
		}
	}
	g := readModelGraphics(root, "kks")
	if g == nil || g.Grade == nil || *g.Grade || g.BloomGain == nil || *g.BloomGain != .45 || g.Bloom == nil || !*g.Bloom {
		t.Fatal(g)
	}
}

func TestModelGraphics(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, "UserData", "config")
	if err := os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(dir, "system.xml")
	write := func(s string) {
		t.Helper()
		if err := os.WriteFile(file, []byte(s), 0600); err != nil {
			t.Fatal(err)
		}
	}
	if readModelGraphics(root, "kk") != nil {
		t.Fatal("missing XML should use preview defaults")
	}
	write(`<System><Etc><rampId>0</rampId><lineWidth>0</lineWidth><lineDepth>0.7</lineDepth><ForegroundEyes>True</ForegroundEyes><Bloom>True</Bloom><SelfShadow>False</SelfShadow><shadowDepth>0.26</shadowDepth><DepthOfField>True</DepthOfField></Etc><Graphic><rampId>9</rampId><lineWidth>NaN</lineWidth><lineDepth>2</lineDepth><Bloom>False</Bloom><shadowDepth>0</shadowDepth><Vignette>1</Vignette><AmplifyOcclus>0</AmplifyOcclus></Graphic></System>`)
	kk, kks := readModelGraphics(root, "kk"), readModelGraphics(root, "kks")
	if kk == nil || kk.Bloom == nil || !*kk.Bloom || kk.ShadowDepth == nil || *kk.ShadowDepth != .26 || kk.SelfShadow == nil || *kk.SelfShadow || kk.DepthOfField == nil || !*kk.DepthOfField || kk.Vignette != nil {
		t.Fatalf("KK defaults: %+v", kk)
	}
	if kks == nil || kks.Bloom == nil || *kks.Bloom || kks.ShadowDepth == nil || *kks.ShadowDepth != 0 || kks.Vignette == nil || !*kks.Vignette || kks.Occlusion == nil || *kks.Occlusion {
		t.Fatalf("KKS defaults: %+v", kks)
	}
	if kk.LineWidth == nil || *kk.LineWidth != 0 || kk.LineDepth == nil || *kk.LineDepth != .7 || kk.ForegroundEyes == nil || !*kk.ForegroundEyes || kks.LineWidth != nil || kks.LineDepth != nil || kks.ForegroundEyes != nil {
		t.Fatal("invalid line or foreground defaults")
	}
	if kk.RampID == nil || *kk.RampID != 0 || kks.RampID == nil || *kks.RampID != 9 {
		t.Fatal("did not preserve game-specific ramp, including zero")
	}
	write(`<System><Etc><rampId>-1</rampId><shadowDepth>NaN</shadowDepth><Bloom>unknown</Bloom></Etc></System>`)
	if cfg := readModelGraphics(root, "kk"); cfg == nil || cfg.RampID != nil || cfg.ShadowDepth != nil || cfg.Bloom != nil {
		t.Fatal("invalid settings applied")
	}
	write("<System>")
	if readModelGraphics(root, "kks") != nil {
		t.Fatal("malformed XML applied")
	}
}
