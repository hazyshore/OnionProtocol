package desktop

import (
	"context"
	"encoding/json"
	"errors"
	"time"
)

// This pipe is independent of the wardrobe preloader. The WebView only
// supplies slider indices and values. All curve data comes from the reader.
func (a *App) ModelSculptPose(id string, changes []ModelShapeEdit) (map[string][][]float64, error) {
	m := &a.model
	m.Lock()
	data := m.sculptPose
	if id == "" || id != m.id || m.editToken() == "" || len(data) == 0 || len(data) > 4<<20 || len(changes) > 96 {
		m.Unlock()
		return nil, errSculpt
	}
	s := &m.sampler
	s.Lock()
	m.Unlock()
	defer s.Unlock()
	for _, e := range changes {
		n := map[string]int{"face": 52, "body": 44}[e.Area]
		if e.Index < 0 || e.Index >= n || !sculptFinite(e.Value, 5) {
			return nil, errSculpt
		}
	}
	if s.worker == nil {
		if err := s.start(a.modelRuntimeDir()); err != nil {
			return nil, err
		}
	}
	p := s.worker
	line, err := json.Marshal(struct {
		Mode    string           `json:"mode"`
		Changes []ModelShapeEdit `json:"changes"`
		Recipe  json.RawMessage  `json:"recipe"`
	}{"sculpt", changes, data})
	if err != nil {
		s.closeWorker()
		return nil, err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 12*time.Second)
	defer cancel()
	reply, err := p.exchange(ctx, line)
	if err != nil || ctx.Err() != nil {
		s.closeWorker()
		return nil, errors.New("形态预览暂不可用，请应用到预览")
	}
	var result struct {
		OK   bool
		Pose map[string][][]float64
	}
	if json.Unmarshal(reply, &result) != nil || !result.OK {
		s.closeWorker()
		return nil, errSculpt
	}
	if s.idle != nil {
		s.idle.Stop()
	}
	p.replies++
	generation := p.replies
	s.idle = time.AfterFunc(90*time.Second, func() {
		s.Lock()
		defer s.Unlock()
		if s.worker == p && p.replies == generation {
			s.closeWorker()
		}
	})
	return result.Pose, nil
}
