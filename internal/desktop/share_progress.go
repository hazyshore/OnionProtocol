package desktop

import (
	"context"
	"io"
	"path/filepath"
	"time"
)

// Byte counters are scoped to the operation. Other share jobs continue to
// report plain item counts. Verification reads affect speed but never add a
// second copy of a file to the overall source byte count.
type ShareProgressView struct {
	ModProgress
	Transfer *ShareTransferProgress `json:"transfer,omitempty"`
}

type ShareTransferProgress struct {
	Stage     string  `json:"stage"`
	Member    string  `json:"member,omitempty"`
	Read      int64   `json:"read"`
	Size      int64   `json:"size"`
	Rate      float64 `json:"rate"`
	Processed int64   `json:"processed"`
	Total     int64   `json:"total"`
}

type shareMeterKey struct{}
type shareMeter struct {
	state               *shareState
	view                ShareTransferProgress
	completed, itemSize int64
	start               time.Time
	intervalBytes       int64
}

func (s *shareState) trackPlan(ctx context.Context, plan *sharePlan) (context.Context, *shareMeter) {
	m := &shareMeter{state: s, start: time.Now()}
	for i := range plan.Entries {
		entry := &plan.Entries[i]
		if entry.Status == "pending" {
			m.view.Total += entry.Bytes
		}
	}
	s.jobMu.Lock()
	s.meter = m
	s.jobMu.Unlock()
	return context.WithValue(ctx, shareMeterKey{}, m), m
}

func (m *shareMeter) next(item *ShareEntry, index, total int) {
	s := m.state
	s.jobMu.Lock()
	defer s.jobMu.Unlock()
	m.completed += m.itemSize
	m.itemSize = item.Bytes
	m.view = ShareTransferProgress{Processed: m.completed, Total: m.view.Total, Size: item.Bytes, Rate: m.view.Rate}
	s.progress = ModProgress{Phase: "正在处理", Current: index, Total: total, File: filepath.Base(item.Source)}
	s.logTask.progress(s.progress)
}

// Snapshot and update the rate at the UI polling cadence, not for every
// buffer. Keep the sample across small files so they also show throughput.
func (a *App) ShareProgress() ShareProgressView {
	s := &a.share
	s.jobMu.Lock()
	defer s.jobMu.Unlock()
	view := ShareProgressView{ModProgress: s.progress}
	if m := s.meter; m != nil {
		now := time.Now()
		if elapsed := now.Sub(m.start); elapsed >= 150*time.Millisecond {
			m.view.Rate = float64(m.intervalBytes) / elapsed.Seconds()
			m.start, m.intervalBytes = now, 0
		}
		snapshot := m.view
		view.Transfer = &snapshot
	}
	return view
}

type shareMeterReader struct {
	shareReader
	meter   *shareMeter
	advance bool
}

// Files in a directory pack are streamed sequentially, as are the two sides
// of each verification. No other operation uses this meter concurrently.
func shareStream(ctx context.Context, in io.Reader, stage, member string, size int64) io.Reader {
	raw := shareReader{ctx, in}
	m, _ := ctx.Value(shareMeterKey{}).(*shareMeter)
	if m == nil {
		return raw
	}
	m.state.jobMu.Lock()
	m.view.Stage, m.view.Member = stage, member
	m.view.Read, m.view.Size = 0, size
	m.state.jobMu.Unlock()
	return &shareMeterReader{raw, m, stage == "copy" || stage == "pack"}
}

func (r *shareMeterReader) Read(p []byte) (int, error) {
	n, err := r.shareReader.Read(p)
	if n > 0 {
		m := r.meter
		m.state.jobMu.Lock()
		m.view.Read += int64(n)
		m.intervalBytes += int64(n)
		if r.advance {
			m.view.Processed = min(m.completed+m.itemSize, m.view.Processed+int64(n))
		}
		m.state.jobMu.Unlock()
	}
	return n, err
}
