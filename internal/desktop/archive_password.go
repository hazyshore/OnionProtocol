package desktop

import (
	"context"
	"errors"
	"strings"
)

var (
	errArchivePasswordRequired = errors.New("压缩包需要密码，或密码不正确")
	errArchivePasswordSkipped  = errors.New("已跳过本次密码输入")
)

type ArchivePasswordRequest struct {
	ID    string `json:"id"`
	Input string `json:"input"`
	Retry bool   `json:"retry"`
}

type archivePasswordReply struct {
	password string
	skip     bool
}

type archivePasswordWait struct {
	request ArchivePasswordRequest
	answer  chan archivePasswordReply
}

func (a *App) ArchiveAnswerPassword(id, password string, skip bool) error {
	a.archive.mu.Lock()
	defer a.archive.mu.Unlock()
	wait := a.archive.password
	if wait == nil || wait.request.ID != id {
		return errors.New("此密码输入请求已结束")
	}
	if !skip && (password == "" || strings.ContainsAny(password, "\x00\r\n")) {
		return errors.New("请输入有效的解包密码")
	}
	a.archive.password = nil
	wait.answer <- archivePasswordReply{password: password, skip: skip}
	return nil
}

func (a *App) waitArchivePassword(ctx context.Context, input string, retry bool) (string, error) {
	wait := &archivePasswordWait{
		request: ArchivePasswordRequest{ID: shareID(), Input: input, Retry: retry},
		answer:  make(chan archivePasswordReply, 1),
	}
	a.archive.mu.Lock()
	a.archive.password = wait
	a.archive.mu.Unlock()
	defer func() {
		a.archive.mu.Lock()
		if a.archive.password == wait {
			a.archive.password = nil
		}
		a.archive.mu.Unlock()
	}()
	select {
	case <-ctx.Done():
		return "", ctx.Err()
	case reply := <-wait.answer:
		if err := ctx.Err(); err != nil {
			return "", err
		}
		if reply.skip {
			return "", errArchivePasswordSkipped
		}
		return reply.password, nil
	}
}

type archiveUnlock struct {
	passwords []string
	ask       func(context.Context, string, bool) (string, error)
	temporary string
}

func (unlock *archiveUnlock) extract(ctx context.Context, tool, target, source, name string) error {
	passwords := unlock.passwords
	if unlock.temporary != "" {
		passwords = []string{"", unlock.temporary}
	}
	err := extractArchive(ctx, tool, target, source, passwords)
	if unlock.ask == nil {
		return err
	}
	retry := false
	for errors.Is(err, errArchivePasswordRequired) {
		password, answerErr := unlock.ask(ctx, name, retry)
		if answerErr != nil {
			return answerErr
		}
		err = extractArchive(ctx, tool, target, source, []string{password})
		if err == nil {
			unlock.temporary = password
			return nil
		}
		retry = true
	}
	return err
}
