package desktop

import (
	"slices"
	"testing"
)

func TestUnityPluginPreferences(t *testing.T) {
	a := &App{repository: &modRepository{profile: t.TempDir()}}
	p, err := a.ModelUnityPluginDefaults("kk")
	if err != nil || !slices.Equal(p.Enabled, unityPluginDefaults) {
		t.Fatal(p, err)
	}
	for _, p := range []UnityPluginChoices{
		{Parameters: []float64{1, 2, 3, 4}}, {Parameters: []float64{0}},
		{nil, []string{"bones"}, nil}, {nil, []string{"bpc"}, nil}, {nil, []string{"colliders"}, nil}, {nil, []string{"material"}, nil}, {nil, []string{"other.dll"}, nil},
		{nil, []string{"api"}, map[string]int{"api": 1, "material": 1}},
		{nil, nil, map[string]int{"color": -1}}, {nil, nil, map[string]int{"bad": 1}},
	} {
		if a.ModelSaveUnityPluginDefaults("kk", p) == nil {
			t.Fatal(p)
		}
	}
	for _, keys := range [][]string{{"api", "material", "color"}, {"api", "bpc", "colliders"}, {}} {
		p := UnityPluginChoices{[]float64{.16, .18, .5, .3}, keys, map[string]int{"material": 1, "color": 1}}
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
