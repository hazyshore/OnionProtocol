package desktop

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"time"
	"unicode/utf16"
	"unicode/utf8"
)

const modelWorkerName = "OnionBindings.exe"

// Invalidate cached reader packets built with the old linear stiffness approximation.
const modelCoreVersion = "onion-character-core-v5"

func (a *App) modelRuntimeDir() string {
	if dir := a.model.session.helperDir; dir != "" {
		return dir
	}
	if dir := unityExecutableDir(); dir != "" {
		return filepath.Join(dir, "OnionBindings")
	}
	return ""
}

func (a *App) ModelRuntimeReady() bool {
	dir := a.modelRuntimeDir()
	if !validSoftwareTool(filepath.Join(dir, modelWorkerName), modelWorkerName) {
		return false
	}
	v, err := os.ReadFile(filepath.Join(dir, "character-core.version"))
	return err == nil && bytes.Equal(bytes.TrimSpace(v), []byte("1"))
}

// Keep cache keys and JSON lines stable even for non-BMP file names.
func modelWorkerRequest(request any) ([]byte, error) {
	data, err := json.Marshal(request)
	if err != nil {
		return nil, err
	}
	const digits = "0123456789abcdef"
	var out []byte
	escape := func(c rune) {
		out = append(out, '\\', 'u', digits[c>>12], digits[(c>>8)&15], digits[(c>>4)&15], digits[c&15])
	}
	for i := 0; i < len(data); {
		if data[i] < utf8.RuneSelf {
			if out != nil {
				out = append(out, data[i])
			}
			i++
			continue
		}
		if out == nil {
			out = make([]byte, i, len(data)+128)
			copy(out, data[:i])
		}
		r, n := utf8.DecodeRune(data[i:])
		i += n
		if r <= 0xffff {
			escape(r)
		} else {
			hi, lo := utf16.EncodeRune(r)
			escape(hi)
			escape(lo)
		}
	}
	if out != nil {
		return out, nil
	}
	return data, nil
}

func runModelWorker(parent context.Context, dir string, request any, limit int64) ([]byte, error) {
	data, err := modelWorkerRequest(request)
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithTimeout(parent, 2*time.Minute)
	defer cancel()
	if !filepath.IsAbs(dir) {
		return nil, errors.New("找不到内置角色解析器")
	}
	cmd := upgradeHiddenCommand(ctx, filepath.Join(dir, modelWorkerName), "--character")
	cmd.Dir = dir
	cmd.Stdin = bytes.NewReader(append(data, '\n'))
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	if err = cmd.Start(); err != nil {
		return nil, err
	}
	packet, err := io.ReadAll(io.LimitReader(stdout, limit+1))
	if int64(len(packet)) > limit || err != nil {
		cancel()
	}
	waitErr := cmd.Wait()
	if int64(len(packet)) > limit {
		return nil, errors.New("模型数据超过预览内存上限")
	}
	if ctx.Err() != nil {
		return nil, ctx.Err()
	}
	if err != nil {
		return nil, err
	}
	if waitErr != nil {
		return nil, fmt.Errorf("独立预览组件运行失败。%w", waitErr)
	}
	packet = bytes.TrimSpace(packet)
	if i := bytes.LastIndexByte(packet, '\n'); i >= 0 {
		packet = packet[i+1:]
	}
	return validateModelPacket(packet)
}

// The Go envelope and outfit readers never use the PNG and mesh payloads.
// Skip plain ASCII string contents only. Keep both quotes and leave all
// escape sequences, control bytes and malformed input to encoding/json.
func modelMetadata(packet []byte) []byte {
	var out []byte
	start := 0
	for _, prefix := range [][]byte{packetImagePrefix, []byte(`"deflate":"`)} {
		scan := start
		for {
			i := bytes.Index(packet[scan:], prefix)
			if i < 0 {
				break
			}
			begin := scan + i + len(prefix)
			n := bytes.IndexByte(packet[begin:], '"')
			if n < 0 {
				return packet
			}
			scan = begin + n + 1
			if n < 4096 {
				continue
			}
			for _, b := range packet[begin : scan-1] {
				if b < 32 || b >= 127 || b == '\\' {
					return packet
				}
			}
			out = append(out, packet[start:begin]...)
			start = scan - 1
		}
	}
	if start == 0 {
		return packet
	}
	return append(out, packet[start:]...)
}

func validateModelPacket(packet []byte) ([]byte, error) {
	var reply struct {
		OK    bool
		Error string
	}
	if json.Unmarshal(modelMetadata(packet), &reply) != nil {
		return nil, errors.New("预览组件没有返回有效数据")
	}
	if !reply.OK {
		if reply.Error == "" {
			return nil, errors.New("游戏资源解析失败")
		}
		return nil, errors.New(reply.Error)
	}
	return packet, nil
}
