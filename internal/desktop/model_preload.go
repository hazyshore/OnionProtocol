package desktop

import (
	"context"
	"sync/atomic"
	"time"
)

// Bound the entire in-memory wardrobe, including the current packet. The
// reader still checks its full request hash, file stamps and resource scope
// on every actual switch. Tags below are for scheduling and the UI only.
const wardrobeSlots = 12
const wardrobeBytes = 384 << 20

type outfitGroup struct {
	token      string
	shoes      int
	bones, fit bool
}
type cachedOutfit struct {
	group outfitGroup
	index int
}

func (s *modelSession) tagOutfit(packet []byte, group outfitGroup, index int) bool {
	s.Lock()
	defer s.Unlock()
	for i, e := range s.entries {
		if len(packet) > 0 && len(e.packet) > 0 && &packet[0] == &e.packet[0] {
			s.entries[i].outfit = cachedOutfit{group, index}
			return true
		}
	}
	return false
}

// The UI asks for the next step only while the same preview is visible.
// It never supplies a file path or a privileged read token.
type outfitPlan struct {
	group    outfitGroup
	stages   []int
	job      *outfitJob
	finished bool
}
type outfitJob struct {
	cachedOutfit
	stage    atomic.Int32
	cancel   context.CancelFunc
	done     chan struct{}
	retained bool
}

const (
	outfitSkipped   = -1
	outfitWaiting   = 0
	outfitCard      = 1
	outfitMods      = 2
	outfitResources = 3
	outfitVerify    = 4
	outfitReady     = 5
)

func (j *outfitJob) mark(step string) {
	switch step {
	case "character":
		j.stage.Store(outfitMods)
	case "plugins":
		j.stage.Store(outfitResources)
	case "worker":
		j.stage.Store(outfitVerify)
	}
}

func (m *modelPreview) stopPreload() {
	if p := m.wardrobe; p != nil && p.job != nil {
		p.job.cancel()
		p.job = nil
	}
}

// Called with the model lock held. Join a matching in-flight read rather
// than killing it at the last moment. Never queue a click behind another suit.
func (m *modelPreview) takePreload(path string, index, shoes int, external string, bones, fit bool) *outfitJob {
	p := m.wardrobe
	if p == nil || p.job == nil {
		return nil
	}
	j := p.job
	p.job = nil
	if path == m.sourcePath && external == "" && index == j.index && (shoes == j.group.shoes || shoes == -1 && !m.unityInfo.HasShoeChoice) && bones == j.group.bones && fit == j.group.fit {
		return j
	}
	j.cancel()
	return nil
}

type ModelOutfitStatus struct {
	Stages  []int `json:"stages"`
	Pending bool  `json:"pending"`
}

func (a *App) ModelPreloadOutfits(id string) ModelOutfitStatus {
	m := &a.model
	m.Lock()
	defer m.Unlock()
	p := m.wardrobe
	if p == nil || id == "" || id != m.id || m.pending != "" || m.sourceToken != p.group.token {
		return ModelOutfitStatus{}
	}
	if p.job == nil && !p.finished {
		if modelMemoryPressure() {
			p.finished = true
		} else if m.session.TryLock() {
			m.session.wardrobe = true
			next := p.next(m.outfit, m.session.entries)
			m.session.Unlock()
			if next < 0 {
				p.finished = true
			} else {
				ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
				j := &outfitJob{cachedOutfit: cachedOutfit{p.group, next}, cancel: cancel, done: make(chan struct{})}
				j.stage.Store(outfitCard)
				p.job = j
				go a.preloadOutfit(ctx, m.sourcePath, p, j)
			}
		}
	}
	stages := append([]int(nil), p.stages...)
	if j := p.job; j != nil {
		stages[j.index] = int(j.stage.Load())
	}
	return ModelOutfitStatus{Stages: stages, Pending: !p.finished}
}

// Refresh marks after every read, including evictions. Stop on pressure
// instead of cycling through the same evicted packets indefinitely.
func (p *outfitPlan) next(current int, entries []modelPacketEntry) int {
	ready := make(map[int]bool, len(entries))
	for _, e := range entries {
		if e.outfit.group == p.group {
			ready[e.outfit.index] = true
		}
	}
	next := -1
	evicted := false
	for i, state := range p.stages {
		if ready[i] {
			p.stages[i] = outfitReady
		} else if state == outfitReady {
			p.stages[i] = outfitSkipped
			evicted = true
		} else if i != current && state == outfitWaiting && next < 0 {
			next = i
		}
	}
	if evicted || len(ready) >= wardrobeSlots {
		return -1
	}
	return next
}

func (a *App) preloadOutfit(ctx context.Context, path string, p *outfitPlan, j *outfitJob) {
	defer close(j.done)
	defer j.cancel()
	_, err := a.readModelOutfit(ctx, "", path, j.index, j.group.shoes, "", j.group.bones, j.group.fit, j.mark, j, nil)
	m := &a.model
	m.Lock()
	defer m.Unlock()
	if m.wardrobe != p || p.job != j {
		return
	}
	p.job = nil
	if err != nil || !j.retained {
		p.stages[j.index] = outfitSkipped
		if ctx.Err() != nil || err == context.Canceled || err == nil {
			p.finished = true
		}
	}
}
