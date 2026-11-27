package desktop

import (
	"context"
	"errors"
	"maps"
	"net/http"
	"slices"
	"sync"
	"time"
)

type CheckinEvent struct {
	Time    string `json:"time"`
	Site    string `json:"site,omitempty"`
	Message string `json:"message"`
}

type CheckinSnapshot struct {
	ID      string            `json:"id"`
	Busy    bool              `json:"busy"`
	Done    int               `json:"done"`
	Total   int               `json:"total"`
	States  map[string]string `json:"states"`
	LastRun map[string]string `json:"last_run"`
	Events  []CheckinEvent    `json:"events"`
}

type CheckinRunRequest struct {
	Form  CheckinSaveRequest `json:"form"`
	Sites []string           `json:"sites"`
	Force bool               `json:"force"`
}

type CheckinStartResult struct {
	Config   CheckinConfigView `json:"config"`
	Snapshot CheckinSnapshot   `json:"snapshot"`
}

type checkinState struct {
	mu          sync.Mutex
	file        string
	legacyFiles []string
	loaded      bool
	record      checkinRecord
	task        CheckinSnapshot
	cancel      context.CancelFunc
	client      *http.Client
	now         func() time.Time
	logs        *runtimeLog
}

func (s *checkinState) clock() time.Time {
	if s.now != nil {
		return s.now()
	}
	return time.Now()
}

func (a *App) CheckinConfig() (CheckinConfigView, error) {
	s := &a.checkin
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.loadLocked(); err != nil {
		return CheckinConfigView{}, err
	}
	return s.record.view(), nil
}

func (a *App) CheckinSave(input CheckinSaveRequest) (CheckinConfigView, error) {
	s := &a.checkin
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.task.Busy {
		return CheckinConfigView{}, errors.New("请等待签到任务结束")
	}
	if err := s.loadLocked(); err != nil {
		return CheckinConfigView{}, err
	}
	if err := s.applyLocked(input); err != nil {
		return CheckinConfigView{}, err
	}
	s.logs.add("签到助手", "配置已保存。")
	return s.record.view(), nil
}

func (s *checkinState) snapshotLocked() CheckinSnapshot {
	view := s.task
	view.States = maps.Clone(view.States)
	view.LastRun = maps.Clone(s.record.LastRun)
	view.Events = slices.Clone(view.Events)
	return view
}

func (a *App) CheckinStatus() CheckinSnapshot {
	s := &a.checkin
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.snapshotLocked()
}

func (a *App) CheckinStart(input CheckinRunRequest) (CheckinStartResult, error) {
	selected := make([]string, 0, len(checkinSites))
	for _, site := range checkinSites {
		if slices.Contains(input.Sites, site) {
			selected = append(selected, site)
		}
	}
	if len(selected) == 0 {
		return CheckinStartResult{}, errors.New("请至少选择一个要运行的站点")
	}
	s := &a.checkin
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.task.Busy {
		return CheckinStartResult{}, errors.New("签到任务已在运行")
	}
	if err := s.loadLocked(); err != nil {
		return CheckinStartResult{}, err
	}
	if err := s.applyLocked(input.Form); err != nil {
		return CheckinStartResult{}, err
	}
	parent := a.ctx
	if parent == nil {
		parent = context.Background()
	}
	ctx, cancel := context.WithCancel(parent)
	s.task = CheckinSnapshot{
		ID: shareID(), Busy: true, Total: len(selected),
		States: map[string]string{checkinZOD: "idle", checkinMguawu: "idle"},
	}
	s.eventLocked("", "配置已保存。")
	s.cancel = cancel
	go s.run(ctx, selected, input.Force, s.record)
	return CheckinStartResult{Config: s.record.view(), Snapshot: s.snapshotLocked()}, nil
}

func (a *App) stopCheckin() {
	s := &a.checkin
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.cancel != nil {
		s.cancel()
	}
}

func (s *checkinState) event(site, message string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.eventLocked(site, message)
}

func (s *checkinState) eventLocked(site, message string) {
	s.task.Events = append(s.task.Events, CheckinEvent{Time: s.clock().Format(time.TimeOnly), Site: site, Message: message})
	if site != "" {
		s.logs.add("签到助手", "%s: %s", checkinSiteName(site), message)
	} else {
		s.logs.add("签到助手", "%s", message)
	}
}

func (s *checkinState) run(ctx context.Context, sites []string, force bool, saved checkinRecord) {
	failed := false
	var completed []string
	for _, site := range sites {
		if ctx.Err() != nil {
			break
		}
		today := s.clock().Format(time.DateOnly)
		s.mu.Lock()
		s.task.States[site] = "running"
		s.mu.Unlock()
		s.event(site, "开始")
		skipped := !force && saved.LastRun[site] == today
		message := "今天已经运行过，已跳过"
		var err error
		if !skipped {
			message, err = s.runSite(ctx, site, today, saved)
		}
		s.mu.Lock()
		if err == nil {
			s.task.States[site] = "success"
			if !skipped {
				completed = append(completed, site)
			}
		} else {
			failed = true
			s.task.States[site] = "error"
			message = "失败 - " + err.Error()
		}
		s.task.Done++
		s.eventLocked(site, message)
		s.mu.Unlock()
	}
	end := "任务结束：全部完成"
	if ctx.Err() != nil {
		end = "任务已取消"
	} else if failed {
		end = "任务结束：存在失败项"
	}
	s.mu.Lock()
	if len(completed) > 0 {
		next := s.record
		next.LastRun = maps.Clone(next.LastRun)
		date := s.clock().Format(time.DateOnly)
		for _, site := range completed {
			next.LastRun[site] = date
		}
		if err := s.saveLocked(next); err != nil {
			s.record = next
			s.eventLocked("", "签到已完成，但今日运行记录未能写入磁盘。")
		}
	}
	s.eventLocked("", end)
	s.task.Busy = false
	if s.cancel != nil {
		s.cancel()
		s.cancel = nil
	}
	s.mu.Unlock()
}

func (s *checkinState) runSite(ctx context.Context, site, today string, saved checkinRecord) (string, error) {
	client, err := newCheckinSession(site, saved.Settings.siteURL(site), saved.Cookies[site], s.client)
	if err != nil {
		return "", err
	}
	log := func(message string) { s.event(site, message) }
	if site == checkinZOD {
		return client.signZOD(ctx, saved.Settings.ZOD, log)
	}
	return client.signMguawu(ctx, saved.Settings.Mguawu, today, log)
}
