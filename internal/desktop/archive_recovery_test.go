package desktop

import (
	"archive/zip"
	"bytes"
	"context"
	"hash/crc32"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestArchiveTemporaryPassword(t *testing.T) {
	tool := testSevenZipPath()
	if tool == "" {
		t.Skip("7-Zip is not available")
	}
	for _, fixture := range []struct {
		ext  string
		args []string
	}{
		{"7z", []string{"-mhe=on"}},
		{"zip", []string{"-mem=AES256"}},
	} {
		t.Run(fixture.ext, func(t *testing.T) {
			base := t.TempDir()
			body := []byte("temporary password sample")
			input, secret := filepath.Join(base, "locked."+fixture.ext), "only-for-this-test"
			if err := os.WriteFile(filepath.Join(base, "sample.txt"), body, 0o600); err != nil {
				t.Fatal(err)
			}
			args := append([]string{"a", "-p" + secret}, fixture.args...)
			if _, err := runArchiveTool(context.Background(), tool, base, append(args, input, "sample.txt")...); err != nil {
				t.Fatal(err)
			}
			ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
			defer cancel()
			app := &App{ctx: ctx, archive: archiveState{file: filepath.Join(base, "prefs.json"), tool: tool}}
			output := filepath.Join(base, "output")
			if _, err := app.ArchiveSaveSettings(ArchiveSettings{Unpack: output}); err != nil {
				t.Fatal(err)
			}
			type completed struct {
				result ArchiveJobResult
				err    error
			}
			done := make(chan completed, 1)
			request := ArchiveRequest{Mode: "unpack", Paths: []string{input}}
			start := func() {
				go func() {
					result, err := app.ArchiveExecute(request)
					done <- completed{result, err}
				}()
			}
			ticker := time.NewTicker(15 * time.Millisecond)
			defer ticker.Stop()
			wait := func() ArchivePasswordRequest {
				t.Helper()
				for {
					select {
					case <-ticker.C:
						if password := app.ArchiveProgress().Password; password != nil {
							return *password
						}
					case terminal := <-done:
						t.Fatalf("job ended before prompting: %+v, %v", terminal.result, terminal.err)
					case <-ctx.Done():
						t.Fatal("password prompt timed out")
					}
				}
			}
			finish := func() completed {
				t.Helper()
				select {
				case terminal := <-done:
					if terminal.err != nil {
						t.Fatal(terminal.err)
					}
					return terminal
				case <-ctx.Done():
					t.Fatal("archive did not finish after submitting the prompt")
					return completed{}
				}
			}
			start()
			first := wait()
			if first.Input != filepath.Base(input) || first.Retry {
				t.Fatalf("first password prompt: %+v", first)
			}
			if err := app.ArchiveAnswerPassword(first.ID, "", false); err == nil {
				t.Fatal("empty password was accepted")
			}
			if err := app.ArchiveAnswerPassword(first.ID, "incorrect", false); err != nil {
				t.Fatal(err)
			}
			retry := wait()
			if retry.ID == first.ID || !retry.Retry {
				t.Fatalf("incorrect password did not cause a new retry prompt: %+v", retry)
			}
			if err := app.ArchiveAnswerPassword(first.ID, secret, false); err == nil {
				t.Fatal("stale password response was accepted")
			}
			if err := app.ArchiveAnswerPassword(retry.ID, secret, false); err != nil {
				t.Fatal(err)
			}
			if job := finish().result; job.Status != "success" || job.Completed != 1 {
				t.Fatalf("temporary password did not open archive: %+v", job)
			}
			got, err := os.ReadFile(filepath.Join(output, "sample.txt"))
			if err != nil || !bytes.Equal(got, body) {
				t.Fatalf("extracted contents differ: %q, %v", got, err)
			}
			if strings.Contains(app.RuntimeLogRead(0).Text, secret) {
				t.Fatal("temporary password appeared in the runtime log")
			}
			if prefs, err := app.ArchiveGetPreferences(); err != nil || len(prefs.Unpack.Passwords) > 0 {
				t.Fatalf("temporary password was saved to the password book: %v", err)
			}
			start()
			next := wait()
			if err := app.ArchiveAnswerPassword(next.ID, "", true); err != nil {
				t.Fatal(err)
			}
			if job := finish().result; job.Status != "failed" || job.Cancelled || len(job.Items) != 1 || !strings.Contains(job.Items[0].Error, "跳过本次密码输入") {
				t.Fatalf("skip should leave the item unprocessed: %+v", job)
			}
			start()
			_ = wait()
			app.ArchiveCancel()
			if job := finish().result; !job.Cancelled || app.ArchiveProgress().Password != nil {
				t.Fatalf("job cancellation did not release the password prompt: %+v", job)
			}
		})
	}
}

func TestArchiveRepairFailurePreservesFiles(t *testing.T) {
	tool := testSevenZipPath()
	if tool == "" {
		t.Skip("7-Zip is not available")
	}
	run := func(t *testing.T, repair string, damaged []byte, expected string) []byte {
		t.Helper()
		base := t.TempDir()
		source := filepath.Join(base, "damaged.zip")
		if err := os.WriteFile(source, damaged, 0o600); err != nil {
			t.Fatal(err)
		}
		output := filepath.Join(base, "output")
		if err := os.Mkdir(output, 0o700); err != nil {
			t.Fatal(err)
		}
		collision := strings.Replace(expected, "_提取保留_1", "", 1)
		if err := os.WriteFile(filepath.Join(output, collision), []byte("keep existing"), 0o600); err != nil {
			t.Fatal(err)
		}
		input, err := shareSingleFile(source)
		if err != nil {
			t.Fatal(err)
		}
		group := archiveSourceGroup{directory: base, files: []shareInputFile{input}}
		unlock := archiveUnlock{passwords: []string{""}}
		ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
		defer cancel()
		where, warning, partial, err := unpackArchiveGroup(ctx, tool, repair, output, "", group, ArchiveUnpackOptions{DeleteSource: true}, &unlock)
		if where != output || partial || err == nil || !strings.Contains(warning, expected) {
			t.Fatalf("failed archive did not report the preserved version: %q, %q, %v, %v", where, warning, partial, err)
		}
		for path, want := range map[string][]byte{source: damaged, filepath.Join(output, collision): []byte("keep existing")} {
			if got, err := os.ReadFile(path); err != nil || !bytes.Equal(got, want) {
				t.Fatalf("unexpected contents of %s: %q, %v", path, got, err)
			}
		}
		if entries, err := os.ReadDir(output); err != nil || len(entries) != 2 {
			t.Fatalf("unexpected output or temporary files: %v, %v", entries, err)
		}
		preserved, err := os.ReadFile(filepath.Join(output, expected))
		if err != nil {
			t.Fatal(err)
		}
		return preserved
	}
	t.Run("original", func(t *testing.T) {
		damaged := []byte("broken input")
		if got := run(t, "", damaged, "damaged_提取保留_1.zip"); !bytes.Equal(got, damaged) {
			t.Fatal("fallback changed the original bytes")
		}
	})
	t.Run("rebuilt", func(t *testing.T) {
		winrar, _ := filepath.Abs("../../third_party/winrar/WinRAR.exe")
		if _, err := os.Stat(winrar); err != nil {
			t.Skip("WinRAR is not available")
		}
		data := bytes.Repeat([]byte("repair fixture"), 100)
		var buffer bytes.Buffer
		writer := zip.NewWriter(&buffer)
		entry, err := writer.CreateRaw(&zip.FileHeader{
			Name: "recovered.txt", Method: zip.Store, CRC32: crc32.ChecksumIEEE(data),
			CompressedSize64: uint64(len(data)), UncompressedSize64: uint64(len(data)),
		})
		if err != nil {
			t.Fatal(err)
		}
		if _, err := entry.Write(data); err != nil {
			t.Fatal(err)
		}
		if err := writer.Flush(); err != nil {
			t.Fatal(err)
		}
		localEnd := buffer.Len()
		if err := writer.Close(); err != nil {
			t.Fatal(err)
		}
		// Keep a recognizable local header, drop its central directory, and invalidate the data CRC.
		damaged := buffer.Bytes()[:localEnd]
		damaged[localEnd-len(data)] ^= 0xff
		preserved := run(t, winrar, damaged, "rebuilt.damaged_temp_提取保留_1.zip")
		rebuilt, err := zip.NewReader(bytes.NewReader(preserved), int64(len(preserved)))
		if err != nil || len(rebuilt.File) != 1 || rebuilt.File[0].Name != "recovered.txt" || bytes.Equal(preserved, damaged) {
			t.Fatalf("WinRAR's rebuilt file was not retained: %v", err)
		}
	})
	if archivePasswordDiagnostic("ERROR: C:\\example\\wrong password.zip") {
		t.Fatal("filename was mistaken for a password diagnostic")
	}
}
