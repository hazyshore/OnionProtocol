package desktop

import (
	"slices"
	"strings"
	"testing"
)

func TestUnityPluginTrust(t *testing.T) {
	a := &App{repository: &modRepository{profile: t.TempDir()}}
	token := strings.Repeat("ed", 32)
	p := UnityPluginChoices{Enabled: []string{"api"}, Trusted: []string{token}}
	if err := a.ModelSaveUnityPluginDefaults("kk", p); err != nil {
		t.Fatal(err)
	}
	got, err := a.ModelUnityPluginDefaults("kk")
	if err != nil || !slices.Equal(got.Trusted, p.Trusted) {
		t.Fatal(got, err)
	}
	if other, err := a.ModelUnityPluginDefaults("kks"); err != nil || len(other.Trusted) > 0 {
		t.Fatal(other, err)
	}
	for _, tokens := range [][]string{{"all"}, {token, token}, {token + ",trust"}, {strings.Repeat("x", 64)}, make([]string, 129)} {
		p.Trusted = tokens
		if p.validate() == nil {
			t.Fatal("invalid approval", tokens)
		}
	}
	p.Trusted = nil
	if err := a.ModelSaveUnityPluginDefaults("kk", p); err != nil {
		t.Fatal(err)
	}
	if got, err := a.ModelUnityPluginDefaults("kk"); err != nil || len(got.Trusted) > 0 {
		t.Fatal(got, err)
	}
}

func TestUnityPluginPreferences(t *testing.T) {
	a := &App{repository: &modRepository{profile: t.TempDir()}}
	p, err := a.ModelUnityPluginDefaults("kk")
	if err != nil || !slices.Equal(p.Enabled, unityPluginDefaults) {
		t.Fatal(p, err)
	}
	for _, p := range []UnityPluginChoices{
		{Parameters: []float64{1, 2, 3, 4}}, {Parameters: []float64{0}},
		{nil, nil, []string{"bones"}, nil}, {nil, nil, []string{"bpc"}, nil}, {nil, nil, []string{"colliders"}, nil}, {nil, nil, []string{"material"}, nil}, {nil, nil, []string{"other.dll"}, nil},
		{nil, nil, []string{"api"}, map[string]int{"api": 1, "material": 1}},
		{nil, nil, nil, map[string]int{"color": -1}}, {nil, nil, nil, map[string]int{"bad": 1}},
	} {
		if a.ModelSaveUnityPluginDefaults("kk", p) == nil {
			t.Fatal(p)
		}
	}
	for _, keys := range [][]string{{"api", "material", "color"}, {"api", "bpc", "colliders"}, {}} {
		p := UnityPluginChoices{nil, []float64{.16, .18, .5, .3}, keys, map[string]int{"material": 1, "color": 1}}
		if err := a.ModelSaveUnityPluginDefaults("kk", p); err != nil {
			t.Fatal(err)
		}
		saved, err := a.ModelUnityPluginDefaults("kk")
		if err != nil || !slices.Equal(saved.Enabled, keys) || saved.Links["color"] != 1 || !slices.Equal(p.Parameters, saved.Parameters) {
			t.Fatal(saved, err)
		}
	}
	if other, e := a.ModelUnityPluginDefaults("kks"); e != nil || !slices.Equal(other.Enabled, unityPluginDefaults) {
		t.Fatal(other, e)
	}
	if _, err := a.ModelUnityPluginDefaults("../"); err == nil {
		t.Fatal("invalid game")
	}
}
