package desktop

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

// Both editions use KoiKatuClothes. Prefer the user's wardrobe directory
// (KK outfits also work in KKS), then probe the first clothes block only.
func (a *App) fittingEdition(path string, prefix []byte) string {
	inWardrobe := func(game string) bool {
		dir := a.modelCoordinateDir(game)
		rel, err := filepath.Rel(dir, path)
		return filepath.IsAbs(dir) && err == nil && filepath.IsLocal(rel)
	}
	kk, kks := inWardrobe("kk"), inWardrobe("kks")
	if kk != kks {
		if kks {
			return "kks"
		}
		return "kk"
	}
	b := editorBuffer{data: prefix, at: 4}
	if _, err := b.span(1); err != nil {
		return "kk"
	}
	if _, err := b.span(1); err != nil {
		return "kk"
	}
	size, n := binary.Uvarint(prefix[b.at:])
	if n > 0 && n <= 5 && size <= uint64(len(prefix)-b.at-n) {
		pos := b.at + n + int(size) + 8 // coordinate and clothing block lengths
		if pos < len(prefix) && bytes.HasPrefix(prefix[pos+1:], []byte("\xa7version\xa50.0.2")) {
			return "kks"
		}
	}
	return "kk"
}

// The stock presets_f_00 bundle contains an uncompressed Unity TextAsset.
// Match its length-prefixed, padded name and exact byte span, never a
// thumbnail or an arbitrary PNG found elsewhere in the bundle.
func fittingPreset(bundle []byte, game string) []byte {
	if !bytes.HasPrefix(bundle, []byte("UnityFS\x00")) {
		return nil
	}
	data := stockTextAsset(bundle, "ill_Default_Female")
	if !validFittingCard(data, game) {
		return nil
	}
	return data
}

func validFittingCard(data []byte, game string) bool {
	card, err := parseEditorCard(data)
	return err == nil && !card.truncated && card.game == game && card.block("Custom") != nil && card.block("Coordinate") != nil
}

// Reuse the normal preview, re-edit and save paths with a verified local
// source. No game files or cards from the user's library are modified.
func (a *App) ModelFittingCharacter(coordinate string) (string, error) {
	input, err := shareSingleFile(coordinate)
	if err != nil {
		return "", err
	}
	invalid := errors.New("请选择服装卡 PNG")
	if !strings.EqualFold(filepath.Ext(coordinate), ".png") || input.info.Size() > editorMaxCardBytes {
		return "", invalid
	}
	f, err := input.open()
	if err != nil {
		return "", err
	}
	defer f.Close()
	meta, err := inspectOpenCard(f, input.info.Size(), 128)
	if err != nil || meta == nil || meta.Kind != "coordinate" {
		return "", invalid
	}
	var probe [1024]byte
	n, _ := f.ReadAt(probe[:], meta.PNGBytes)
	game, root, err := a.previewInstallation(a.fittingEdition(coordinate, probe[:n]))
	if err != nil {
		return "", err
	}
	return a.fittingCharacter(game, root)
}

func (a *App) fittingCharacter(game, root string) (string, error) {
	if data := gameMannequin(root, game); data != nil {
		return a.cacheFittingCard(game, "mannequin.png", data)
	}
	src, err := os.Open(filepath.Join(root, "abdata", "custom", "presets_f_00.unity3d"))
	if err != nil {
		return "", nil
	}
	defer src.Close()
	const limit = 8 << 20
	bundle, err := io.ReadAll(io.LimitReader(src, limit+1))
	if err != nil || len(bundle) > limit {
		return "", nil
	}
	return a.cacheFittingCard(game, "ill_Default_Female.png", fittingPreset(bundle, game))
}

func (a *App) cacheFittingCard(game, name string, data []byte) (string, error) {
	if data == nil || a.repository.profile == "" {
		return "", nil
	}
	dir := filepath.Join(a.repository.profile, "preview-models", game, fmt.Sprintf("%x", sha256.Sum256(data)))
	if err := os.MkdirAll(dir, 0700); err != nil {
		return "", err
	}
	path := filepath.Join(dir, name)
	if st, statErr := os.Lstat(path); statErr == nil && st.Mode().IsRegular() && st.Size() == int64(len(data)) {
		if cached, e := os.ReadFile(path); e == nil && bytes.Equal(cached, data) {
			return path, nil
		}
	}
	if err := editorVerifiedPut(path, data, true); err != nil {
		return "", err
	}
	return path, nil
}
