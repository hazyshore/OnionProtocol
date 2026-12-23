package desktop

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestOutfitPriorityAndStop(t *testing.T) {
	for _, action := range []string{"same", "other", "shoes", "trial", "stop"} {
		t.Run(action, func(t *testing.T) {
			a := &App{}
			m := &a.model
			m.sourcePath = "card"
			g := outfitGroup{"token", 1, true, true}
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			j := &outfitJob{cachedOutfit: cachedOutfit{g, 1}, cancel: cancel}
			m.wardrobe = &outfitPlan{group: g, job: j}
			i, shoes, external := 1, 1, ""
			switch action {
			case "other":
				i = 2
			case "shoes":
				shoes = 0
			case "trial":
				external = "file"
			case "stop":
				a.ModelStop()
				if ctx.Err() == nil || m.wardrobe != nil {
					t.Fatal("preload still active")
				}
				return
			}
			join := m.takePreload("card", i, shoes, external, true, true)
			if (join == j) != (action == "same") || (ctx.Err() == nil) != (action == "same") || m.wardrobe.job != nil {
				t.Fatal("mismatched handover")
			}
		})
	}
}

func TestOutfitCacheBound(t *testing.T) {
	s := modelSession{wardrobe: true}
	for i := 0; i < wardrobeSlots+3; i++ {
		b := []byte{byte(i)}
		s.remember([32]byte{byte(i)}, b)
		if !s.tagOutfit(b, outfitGroup{token: "card"}, i) {
			t.Fatal("packet not tagged")
		}
	}
	if len(s.entries) != wardrobeSlots || s.entries[wardrobeSlots-1].outfit.index != 3 {
		t.Fatal("unexpected eviction")
	}
	s.clear()
	if s.wardrobe || len(s.entries) != 0 {
		t.Fatal("retained cache")
	}
}

func TestOutfitPlan(t *testing.T) {
	g := outfitGroup{token: "card", shoes: 1, bones: true, fit: true}
	p := outfitPlan{group: g, stages: make([]int, 7)}
	entries := []modelPacketEntry{{outfit: cachedOutfit{group: g, index: 0}}}
	for i := 1; i < 7; i++ {
		if n := p.next(0, entries); n != i {
			t.Fatalf("next %d want %d", n, i)
		}
		entries = append(entries, modelPacketEntry{outfit: cachedOutfit{group: g, index: i}})
	}
	if p.next(0, entries) != -1 || p.stages[6] != outfitReady {
		t.Fatal(p.stages)
	}
	if p.next(0, entries[2:]) != -1 || p.stages[1] != outfitSkipped {
		t.Fatal("stale ready or retry loop")
	}
	for _, v := range []outfitGroup{{"card", 0, true, true}, {"other", 1, true, true}, {"card", 1, false, true}, {"card", 1, true, false}} {
		q := outfitPlan{group: v, stages: make([]int, 7)}
		if q.next(0, entries) != 1 || q.stages[1] != outfitWaiting {
			t.Fatal("crossed settings", v)
		}
	}
}

func TestLocalOutfitPreload(t *testing.T) {
	path := os.Getenv("ONION_TEST_PRELOAD_CARD")
	if path == "" || modelMemoryPressure() {
		t.Skip("local reader and card required")
	}
	cache, _ := os.UserCacheDir()
	profile := filepath.Join(cache, "OnionProtocol")
	a := &App{repository: newModRepository(filepath.Join(profile, "V3"), filepath.Join(profile, "cache"), legacyModConfig(profile))}
	defer a.ModelStop()
	a.model.session.helperDir = os.Getenv("ONION_TEST_CHARACTER_CORE")
	hit := false
	a.model.observe = func(name string) {
		if name == "packetHit" {
			hit = true
		}
	}
	open := func(i int) ModelInfo {
		hit = false
		start := time.Now()
		info, err := a.ModelOpen(path, i)
		if err != nil {
			t.Fatal(err)
		}
		t.Log("outfit", info.Outfit, "cached", hit, "load", time.Since(start), "bytes", len(a.model.packet))
		return info
	}
	info := open(0)
	if info.Outfits < 2 {
		t.Skip("single outfit")
	}
	before := &a.model.packet[0]
	start := time.Now()
	prev := ""
	for {
		st := a.ModelPreloadOutfits(info.ID)
		if val := fmt.Sprint(st.Stages); val != prev {
			t.Log(time.Since(start), val)
			prev = val
		}
		if !st.Pending {
			if len(st.Stages) != info.Outfits || st.Stages[1] != outfitReady {
				t.Fatal("not cached", st)
			}
			break
		}
		if time.Since(start) > 3*time.Minute {
			t.Fatal("preload timeout")
		}
		time.Sleep(150 * time.Millisecond)
	}
	if a.model.id != info.ID || &a.model.packet[0] != before || a.model.outfit != 0 {
		t.Fatal("preview changed")
	}
	next := open(1)
	if !hit || next.Outfit != 1 || next.ID == info.ID {
		t.Fatal("stale or cache miss")
	}
	if a.ModelPreloadOutfits(info.ID).Pending {
		t.Fatal("obsolete id accepted")
	}
	a.ModelStop()
	if a.ModelPreloadOutfits(next.ID).Pending || len(a.model.session.entries) > 0 {
		t.Fatal("retained after stop")
	}
}
