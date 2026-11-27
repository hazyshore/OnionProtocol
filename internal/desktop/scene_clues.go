package desktop

import (
	"bytes"
	"context"
	"io"
	"regexp"
	"slices"
	"strings"
)

var (
	sceneWorkspaceKey = []byte("org.njaecha.plugins.treenodenaming’")
	sceneWorkspaceEnd = []byte("’\x00")
	scenePluginList   = []byte("PluginListTool")
	sceneVMDStart     = []byte("<VMDPlaySaveData")
	sceneVMDEnd       = []byte("</VMDPlaySaveData>")
	scenePNGToken     = []byte("PNG")
	sceneSoundTerms   = []string{"sound", "sounds", "audio", "voice", "voices", "moan"}
	sceneSoundRegex   = []string{`3DSE`, `piston`, `\(S\)\s?\w{2,}`, `name="[^"]*moan[^"]*"`, `name="[^"]*piston[^"]*"`, `org\.fox\.thebirdofhermes`}
	sceneSFX          = sceneCuePattern(sceneSoundTerms, sceneSoundRegex)
	sceneWorkspaceSFX = sceneCuePattern(append(slices.Clone(sceneSoundTerms), "sfx"), append(slices.Clone(sceneSoundRegex), "SE", "VA"))
	sceneMotionWords  = sceneCuePattern([]string{"animation", "motion", "move", "armature"}, nil)
	sceneBodyWords    = []string{"body", "hips", "waist", "chest", "thigh", "head", "neck", "shoulder", "hand", "finger", "knee", "foot", "elbow"}
	sceneBodyParts    = sceneCuePattern(sceneBodyWords, nil)
	sceneExtendedBody = sceneCuePattern(append(slices.Clone(sceneBodyWords), "arm", "leg"), nil)
)

type sceneCueMatcher struct {
	pattern  *regexp.Regexp
	prefixes [][]byte
}

func sceneCuePattern(words, expressions []string) sceneCueMatcher {
	patterns := slices.Clone(expressions)
	for _, word := range words {
		patterns = append(patterns, word, strings.ToUpper(word[:1])+word[1:], strings.ToUpper(word))
	}
	compiled := regexp.MustCompile(strings.Join(patterns, "|"))
	compiled.Longest()
	matcher := sceneCueMatcher{pattern: compiled}
	for _, expression := range patterns {
		prefix, _ := regexp.MustCompile(expression).LiteralPrefix()
		if prefix == "" {
			matcher.prefixes = nil
			break
		}
		matcher.prefixes = append(matcher.prefixes, []byte(prefix))
	}
	return matcher
}

type sceneClueSpan struct{ start, end int64 }

type sceneTimelineClues struct {
	sfx, hasWorkspace bool
	movements         int
	bodyParts         int
}

func sceneTokenPositions(data []byte, count int, token []byte, visit func(int)) {
	for pos := 0; pos < count; {
		i := bytes.Index(data[pos:], token)
		if i < 0 || pos+i >= count {
			return
		}
		pos += i
		visit(pos)
		pos += len(token)
	}
}

func scanSceneClues(ctx context.Context, payload *io.SectionReader) (int64, sceneTimelineClues, error) {
	timeline := int64(-1)
	workspace := sceneClueSpan{-1, -1}
	var pluginStarts, pngs, vmdStarts, vmdEnds []int64
	err := scanModCard(ctx, payload, func(data []byte, count int, base int64) error {
		if timeline < 0 {
			if i := shareTimelineOffset(data); i >= 0 && i < count {
				timeline = base + int64(i)
			}
		}
		begin := 0
		if workspace.start < 0 {
			if i := bytes.Index(data, sceneWorkspaceKey); i >= 0 && i < count {
				begin = i + len(sceneWorkspaceKey)
				workspace.start = base + int64(begin)
			}
		}
		if workspace.start >= 0 && workspace.end < 0 {
			// Require at least one byte of workspace data before the closing marker.
			from := max(int64(begin), workspace.start+1-base)
			if from < int64(count) {
				if i := bytes.Index(data[from:], sceneWorkspaceEnd); i >= 0 && from+int64(i) < int64(count) {
					workspace.end = base + from + int64(i)
				}
			}
		}
		if workspace.start < 0 {
			for _, marker := range []struct {
				word []byte
				list *[]int64
			}{{scenePluginList, &pluginStarts}, {scenePNGToken, &pngs}, {sceneVMDStart, &vmdStarts}, {sceneVMDEnd, &vmdEnds}} {
				sceneTokenPositions(data, count, marker.word, func(i int) {
					at := base + int64(i)
					if bytes.Equal(marker.word, scenePNGToken) && !scenePNGDelimiter(payload, at) {
						return
					}
					if len(*marker.list) < 65536 {
						*marker.list = append(*marker.list, at)
					}
				})
			}
		}
		return nil
	})
	clues := sceneTimelineClues{}
	if err != nil {
		return timeline, clues, err
	}
	sound, body := sceneSFX, sceneBodyParts
	data := payload
	var excluded []sceneClueSpan
	if workspace.start >= 0 && workspace.start < payload.Size() {
		if workspace.end < 0 {
			workspace.end = payload.Size()
		}
		clues.hasWorkspace = true
		sound, body = sceneWorkspaceSFX, sceneExtendedBody
		data = io.NewSectionReader(payload, workspace.start, workspace.end-workspace.start)
	} else {
		excluded = append(sceneExcludedSpans(pluginStarts, pngs, len(scenePluginList), len(scenePNGToken)),
			sceneExcludedSpans(vmdStarts, vmdEnds, len(sceneVMDStart), len(sceneVMDEnd))...)
	}
	err = scanModCard(ctx, data, func(chunk []byte, length int, base int64) error {
		prefix := int(min(2, base))
		var previous [2]byte
		if prefix > 0 {
			if _, err := data.ReadAt(previous[:prefix], base-int64(prefix)); err != nil {
				return err
			}
		}
		clues.sfx = clues.sfx || countSceneCues(sound, chunk, previous[:prefix], length, base, 1, excluded) > 0
		if timeline >= 0 && clues.movements < 2 && clues.bodyParts < 4 {
			clues.movements += countSceneCues(sceneMotionWords, chunk, previous[:prefix], length, base, 2-clues.movements, nil)
			clues.bodyParts += countSceneCues(body, chunk, previous[:prefix], length, base, 4-clues.bodyParts, nil)
		}
		if clues.sfx && (timeline < 0 || clues.movements >= 2 || clues.bodyParts >= 4) {
			return io.EOF
		}
		return nil
	})
	if err == io.EOF {
		err = nil
	}
	return timeline, clues, err
}

func scenePNGDelimiter(r io.ReaderAt, pos int64) bool {
	var before, after [1]byte
	if pos == 0 {
		return false
	}
	_, e1 := r.ReadAt(before[:], pos-1)
	_, e2 := r.ReadAt(after[:], pos+3)
	return e1 == nil && e2 == nil && before[0] != ' ' && after[0] != ' ' && !sceneASCIIWord(before[0]) && !sceneASCIIWord(after[0])
}

func sceneExcludedSpans(starts, ends []int64, startLen, endLen int) []sceneClueSpan {
	var spans []sceneClueSpan
	var until int64
	j := 0
	for _, start := range starts {
		if start < until {
			continue
		}
		for j < len(ends) && ends[j] <= start+int64(startLen) {
			j++
		}
		if j >= len(ends) {
			break
		}
		until = ends[j] + int64(endLen)
		spans = append(spans, sceneClueSpan{start, until})
		j++
	}
	return spans
}

func sceneASCIIWord(c byte) bool {
	return c >= '0' && c <= '9' || c >= 'A' && c <= 'Z' || c >= 'a' && c <= 'z' || c == '_'
}

func countSceneCues(matcher sceneCueMatcher, data, before []byte, length int, base int64, limit int, excluded []sceneClueSpan) int {
	if limit <= 0 || len(matcher.prefixes) > 0 && !slices.ContainsFunc(matcher.prefixes, func(prefix []byte) bool { return bytes.Contains(data, prefix) }) {
		return 0
	}
	left := func(c byte) bool { return sceneASCIIWord(c) || strings.ContainsRune(`[{(.:;'"?+=-`, rune(c)) }
	right := func(c byte) bool { return sceneASCIIWord(c) || strings.ContainsRune(`.:;'"?+=)}]-`, rune(c)) }
	preceding := func(i int) byte {
		if i < 0 {
			return before[len(before)+i]
		}
		return data[i]
	}
	count := 0
	for pos := 0; pos < length && count < limit; {
		loc := matcher.pattern.FindIndex(data[pos:])
		if loc == nil || pos+loc[0] >= length {
			break
		}
		a, b := pos+loc[0], pos+loc[1]
		if a+len(before) >= 2 && left(preceding(a-2)) && left(preceding(a-1)) || b < len(data) && right(data[b]) {
			pos = a + 1
			continue
		}
		absolute := base + int64(a)
		if !slices.ContainsFunc(excluded, func(span sceneClueSpan) bool { return absolute >= span.start && absolute < span.end }) {
			count++
		}
		pos = b
	}
	return count
}
