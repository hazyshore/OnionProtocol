package desktop

import "testing"

func TestAccessoryRootPrefabs(t *testing.T) {
	piece := func(role, archive, bundle, asset string, slot int) modelFields {
		return modelFields{"role": role, "path": archive, "bundle": bundle, "asset": asset, "index": slot}
	}
	pieces := []modelFields{
		piece("accessory", "a", "b", "right", 1),
		piece("accessory", "a", "b", "髪", 2),
		piece("accessory", "a", "b", "right", 3),
		piece("accessory", "a", "b", "inactive", 4),
		piece("accessory", "other", "b", "wrong package", 1),
		piece("accessory", "a", "other", "wrong bundle", 1),
		piece("hair", "a", "b", "wrong role", 1),
	}
	wanted := map[int]bool{1: true, 2: true, 3: true}
	if got := accessoryRootPrefabs(pieces, wanted, "a", "b"); got != `["right","髪"]` {
		t.Fatalf("unexpected prefab selection %q", got)
	}
	if got := accessoryRootPrefabs(pieces, nil, "a", "b"); got != "" {
		t.Fatalf("empty selection %q", got)
	}
}
