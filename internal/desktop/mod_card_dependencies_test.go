package desktop

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"slices"
	"testing"
)

func TestShortModIDsRequireResolverRecords(t *testing.T) {
	raw := []byte("ModID\x01amxs\x04Slot")
	got := map[string]bool{}
	collectModIDRecords(raw, len(raw), got, false)
	collectModIDRecords(raw, len(raw), got, true)
	collectModResolveInfo(map[string]any{"ModID": "slot"}, got, 0)
	collectModResolveInfo(map[string]any{"ModID": "---"}, got, 0)
	if len(got) != 0 {
		t.Fatalf("unstructured or invalid ID accepted: %v", got)
	}
	for _, id := range []string{"a", "00", "amxs", "ab_cd", "短名"} {
		if !collectModResolveInfo([]any{id, 42}, got, 0) || !got[id] {
			t.Fatalf("missed positional ModID %q", id)
		}
	}
}

func TestModCardDependenciesMatchV2SceneRules(t *testing.T) {
	// MessagePack produced by V2's encoder: integer-keyed PluginData with an
	// embedded ResolveInfo blob and a positional ResolveInfo.
	kkex, _ := hex.DecodeString("82d92a636f6d2e62657069732e736964656c6f616465722e756e6976657273616c6175746f7265736f6c7665728200010181a4696e666f92c41f82a54d6f644944b1636f6d2e746573742e656d626564646564a4536c6f742a92ae556e646f747465645a69706d6f6417b7636f6d2e746573742e706c7567696e6c697374746f6f6c81a46461746181a4696e666f91af636f6d2e746573742e706c7567696e")
	index, _ := hex.DecodeString("81a76c7374496e666f9183a46e616d65a44b4b4578a3706f7322a473697a65cc9f")
	noise := []byte("ModID\x01com.test.embedded.noise\x01Slot")
	png := []byte("\x89PNG\r\n\x1a\n")
	name := []byte("【KoiKatuCharaSun】")
	character := []byte{1, 0, 0, 0, byte(len(name))}
	character = append(character, name...)
	character = append(character, 5, '1', '.', '0', '.', '0')
	character = binary.LittleEndian.AppendUint32(character, uint32(len(png)))
	character = append(character, png...)
	character = binary.LittleEndian.AppendUint32(character, uint32(len(index)))
	character = append(character, index...)
	character = binary.LittleEndian.AppendUint64(character, uint64(len(kkex)+len(noise)))
	character = append(character, noise...)
	character = append(character, kkex...)

	head := []byte("\x051.0.0\x01\x00\x00\x00")
	raw := []byte("mOdId\x01com.test.studio\x01Slot ModID\x01com.test.bepinex.plugin\x01Slot ")
	atBoundary := modCardChunkSize - 2
	body := make([]byte, atBoundary)
	copy(body, head)
	body = append(body, raw...)
	body = append(body, character...)
	body = append(body, []byte("ModID\x01com.test.after\x01Slot")...)
	actual, err := archiveCardGUIDs(context.Background(), io.NewSectionReader(bytes.NewReader(body), 0, int64(len(body))), "scene")
	want := []string{"com.test.after", "com.test.embedded", "com.test.studio", "undottedzipmod"}
	if sorted := modTestGUIDs(actual); err != nil || !slices.Equal(sorted, want) {
		t.Fatalf("wanted %v, found %v, err=%v", want, sorted, err)
	}
}

type modTestSceneData struct {
	lastOffset int64
	tail       []byte
	calls      int
}

func (d *modTestSceneData) ReadAt(buffer []byte, offset int64) (int, error) {
	d.calls++
	clear(buffer)
	if offset == 0 {
		copy(buffer, "\x051.0.0\x01\x00\x00\x00")
	}
	if index := d.lastOffset - offset; index >= 0 && index < int64(len(buffer)) {
		copy(buffer[index:], d.tail)
	}
	return len(buffer), nil
}

func TestModCardDependenciesStreamLargeScene(t *testing.T) {
	offset := int64((128 << 20) + 31)
	data := &modTestSceneData{lastOffset: offset, tail: []byte("ModID\x01com.test.last\x01Slot")}
	payload := io.NewSectionReader(data, 0, offset+int64(len(data.tail)))
	actual, err := archiveCardGUIDs(context.Background(), payload, "scene")
	if err != nil || !slices.Equal(modTestGUIDs(actual), []string{"com.test.last"}) {
		t.Fatalf("large scene = %v %v after %d reads", actual, err, data.calls)
	}
}

func TestV2ModCardDependencyParity(t *testing.T) {
	dataset := os.Getenv("ONION_TEST_V2_CARD_PARITY")
	if dataset == "" {
		t.Skip("set ONION_TEST_V2_CARD_PARITY to JSON samples with path, kind, and V2 guids")
	}
	raw, err := os.ReadFile(dataset)
	if err != nil {
		t.Fatal(err)
	}
	var samples []struct {
		Path  string
		Kind  string
		GUIDs []string
	}
	if err := json.Unmarshal(raw, &samples); err != nil || len(samples) == 0 {
		t.Fatalf("invalid parity dataset: %v", err)
	}
	for _, sample := range samples {
		t.Run(filepath.Base(sample.Path), func(t *testing.T) {
			root, err := os.OpenRoot(filepath.Dir(sample.Path))
			if err != nil {
				t.Fatal(err)
			}
			defer root.Close()
			name := filepath.Base(sample.Path)
			info, err := root.Stat(name)
			if err != nil {
				t.Fatal(err)
			}
			meta, err := inspectCard(root, name, info)
			if err != nil || meta == nil || meta.Kind != sample.Kind {
				t.Fatalf("metadata = %+v %v, expected kind %s", meta, err, sample.Kind)
			}
			got, err := readArchiveCardGUIDs(context.Background(), root, name, info, meta)
			if err != nil {
				t.Fatal(err)
			}
			if sorted := modTestGUIDs(got); !slices.Equal(sorted, sample.GUIDs) {
				var absent, extra []string
				for _, guid := range sample.GUIDs {
					if !got[guid] {
						absent = append(absent, guid)
					}
				}
				for _, guid := range sorted {
					if !slices.Contains(sample.GUIDs, guid) {
						extra = append(extra, guid)
					}
				}
				t.Fatalf("V2 has %d, V3 has %d, absent %q, extra %q", len(sample.GUIDs), len(sorted), absent, extra)
			}
		})
	}
	t.Logf("Compared %d cards against V2 output", len(samples))
}

func modTestGUIDs(guids map[string]bool) []string {
	result := make([]string, 0, len(guids))
	for guid := range guids {
		result = append(result, guid)
	}
	slices.Sort(result)
	return result
}
