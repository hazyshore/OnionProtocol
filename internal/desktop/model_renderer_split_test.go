package desktop

import "testing"

func TestPreviewSplitCandidateUsesOnlyVerifiedOutfitProviders(t *testing.T) {
	piece := func(index int, file string) modelFields {
		return modelFields{"role": "accessory", "index": index, "categoryNo": 123, "guid": file,
			"bundle": "abdata/chara/shared.unity3d", "path": file, "asset": "bangs", "size": int64(index + 1)}
	}
	mesh := func(index int, name string) accessoryMesh {
		m := accessoryMesh{Name: "other", Object: name}
		m.PreviewPart.Role = "accessory"
		m.PreviewPart.PartIndex = index
		return m
	}
	raw := []byte(`[{"kind":"renderer","object":2,"slot":0,"name":"bangs_L"},{"kind":"renderer","object":2,"slot":0,"name":"bangs_R"}]`)
	first, second := piece(0, "first"), piece(1, "second")
	find := func(meshes []accessoryMesh, parts ...modelFields) (modelFields, splitTargets) {
		return previewSplitCandidate(modelFields{"pieces": parts}, meshes, raw)
	}
	old := []accessoryMesh{mesh(0, "bangs")}
	next, targets := find(old, first, second)
	if next == nil || len(targets) != 1 {
		t.Fatal("expected one split candidate")
	}
	got := next["pieces"].([]modelFields)[0]
	if got["guid"] != "first" || got["path"] != "second" || got["size"] != int64(2) || first["path"] != "first" {
		t.Fatal(got, first)
	}
	if previewSplitMatches([]accessoryMesh{mesh(0, "bangs_L"), mesh(1, "bangs_R")}, targets) {
		t.Fatal("crossed slots")
	}
	complete := []accessoryMesh{mesh(0, "bangs_L"), mesh(0, "bangs_R")}
	if !previewSplitMatches(complete, targets) {
		t.Fatal("did not accept verified renderer set")
	}
	if x, _ := find(complete, first, second); x != nil {
		t.Fatal("changed already matched asset")
	}
	if x, _ := find(old, first, second, piece(2, "third")); x != nil {
		t.Fatal("ambiguous candidates")
	}
	for k, v := range (modelFields{"categoryNo": 122, "bundle": "abdata/chara/other.unity3d", "missingZipmod": true, "path": "first"}) {
		p := piece(1, "second")
		p[k] = v
		if x, _ := find(old, first, p); x != nil {
			t.Fatalf("unsafe candidate %s", k)
		}
	}
}
