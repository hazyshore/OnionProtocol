package desktop

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"math"
	"slices"
	"strconv"
	"strings"
)

type SceneTimeline struct {
	Classification  string   `json:"classification"`
	Present         bool     `json:"timeline_present"`
	Duration        float64  `json:"duration_seconds"`
	DurationKnown   bool     `json:"duration_known"`
	SFX             bool     `json:"sfx_detected"`
	Confidence      string   `json:"classification_confidence"`
	SFXConfidence   string   `json:"sfx_confidence"`
	Tracks          int      `json:"interpolable_count"`
	Keyframes       int      `json:"keyframe_count"`
	CharacterTracks int      `json:"character_motion_track_count"`
	GuideTracks     int      `json:"guide_object_track_count"`
	Presets         int      `json:"studio_animation_reference_count"`
	ParseError      string   `json:"parse_error"`
	Warnings        []string `json:"warnings"`
	previewTracks   []sceneTimelineTrack
	xmlOffset       int64
	xmlSize         int64
	xmlHash         [sha256.Size]byte
}

type sceneTimelineTrack struct {
	Name      string    `json:"name"`
	ID        string    `json:"id,omitempty"`
	Path      string    `json:"path,omitempty"`
	Reference *string   `json:"reference,omitempty"`
	Target    *int      `json:"target,omitempty"`
	Disabled  bool      `json:"disabled,omitempty"`
	Keyframes int       `json:"keyframes"`
	Times     []float64 `json:"times"`
}

const scenePreviewTracks = 100000
const scenePreviewKeyframes = 256

// Copy original XML slices to preserve plugin-specific attributes, curve
// precision and object indices. Drop groups left empty by the selection.
func writeSelectedTracks(dst io.Writer, raw []byte, selected map[int]bool) error {
	type group struct{ start, kept int }
	var groups []group
	decoder := xml.NewDecoder(bytes.NewReader(raw))
	var out bytes.Buffer
	index, kept := 0, 0
	for {
		start := decoder.InputOffset()
		token, err := decoder.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return err
		}
		switch element := token.(type) {
		case xml.StartElement:
			switch element.Name.Local {
			case "interpolableGroup":
				groups = append(groups, group{out.Len(), kept})
			case "interpolable":
				if err := decoder.Skip(); err != nil {
					return err
				}
				keep := selected[index]
				index++
				if !keep {
					continue
				}
				kept++
			}
		case xml.EndElement:
			if element.Name.Local == "interpolableGroup" {
				last := groups[len(groups)-1]
				groups = groups[:len(groups)-1]
				if last.kept == kept {
					out.Truncate(last.start)
					continue
				}
			}
		}
		out.Write(raw[start:decoder.InputOffset()])
	}
	if kept == 0 || kept != len(selected) {
		return errors.New("找不到所选轨道")
	}
	_, err := out.WriteTo(dst)
	return err
}

// Timeline saves objectIndex as the zero-based rank of a key in Studio's
// sorted object dictionary. Even one missing key can shift subsequent ranks.
func (t *SceneTimeline) bindObjects(objects []sceneObject) {
	if len(t.previewTracks) == 0 {
		return
	}
	keys := make([]int32, len(objects))
	positions := make(map[int32]int, len(objects))
	for i, node := range objects {
		if _, exists := positions[node.DictionaryKey]; exists {
			return
		}
		keys[i] = node.DictionaryKey
		positions[node.DictionaryKey] = i
	}
	slices.Sort(keys)
	for i := range t.previewTracks {
		row := &t.previewTracks[i]
		if row.Reference == nil {
			continue
		}
		index, err := strconv.Atoi(*row.Reference)
		if err == nil && index >= 0 && index < len(keys) {
			target := positions[keys[index]]
			row.Target = &target
		}
	}
}

func defaultSceneTimeline(presets int) SceneTimeline {
	return SceneTimeline{Classification: "static", Confidence: "high", SFXConfidence: "low", Presets: presets, Warnings: []string{}}
}

func inspectSceneTimeline(ctx context.Context, payload *io.SectionReader, presets int, plugin *[2]int64) (SceneTimeline, error) {
	offset, clues, err := scanSceneClues(ctx, payload)
	out := defaultSceneTimeline(presets)
	if err != nil {
		return out, err
	}
	out.SFX = clues.sfx
	if clues.hasWorkspace {
		out.SFXConfidence = "medium"
	}
	var raw []byte
	// Prefer the scene's own plugin block over markers inside embedded cards.
	length := min(payload.Size()-offset, shareTimelineMax+512)
	decode := shareTimelineXML
	if plugin != nil {
		offset, length = plugin[0], plugin[1]
		decode = sceneInfoXML
	}
	if offset >= 0 {
		data, err := shareSceneRead(payload, offset, length)
		if err != nil {
			return out, err
		}
		raw, err = decode(data)
		if err != nil {
			out.unreadable(err)
			return out, nil
		}
		if len(raw) > shareTimelineMax {
			out.unreadable(fmt.Errorf("Timeline XML 超过安全解析上限"))
			return out, nil
		}
		if len(raw) > 0 {
			out.xmlOffset = offset + int64(bytes.Index(data, raw))
		}
	}
	if len(raw) > 0 {
		if err := out.readXML(ctx, raw, clues); err != nil {
			if ctx.Err() != nil {
				return out, ctx.Err()
			}
			out.unreadable(err)
			return out, nil
		}
		if out.Present && out.Tracks > 0 {
			out.xmlSize = int64(len(raw))
			out.xmlHash = sha256.Sum256(raw)
		}
	}
	if !out.Present && presets > 0 {
		out.Confidence = "medium"
		out.Warnings = append(out.Warnings, "发现 Studio 预设动画引用；static 仅表示未使用可识别的 Timeline。")
	}
	return out, nil
}

func (t *SceneTimeline) unreadable(err error) {
	t.Classification, t.Confidence, t.ParseError = "unknown", "low", err.Error()
	switch t.ParseError {
	case "缺少 Timeline XML 根元素":
		t.ParseError = "找到 Timeline 数据标记，但未找到 XML 根节点。"
	case "Timeline XML 未结束":
		t.ParseError = "Timeline XML 根节点不完整。"
	}
	t.Warnings = append(t.Warnings, "Timeline 数据不可读，已标记为未知且未影响其他场景分析。")
}

func (t *SceneTimeline) readXML(ctx context.Context, raw []byte, clues sceneTimelineClues) error {
	type track struct {
		depth, keys int
		preview     int
		character   bool
		guide       bool
	}
	recognized := bytes.Contains(bytes.ToLower(raw[:min(len(raw), 64<<10)]), shareTimelineMarker)
	var hasDuration, hasTrackNodes bool
	var duration string
	var opened []track
	var preview []sceneTimelineTrack
	decoder := xml.NewDecoder(bytes.NewReader(raw))
	depth, tracks, keys, characterTracks, guideTracks := 0, 0, 0, 0, 0
	for i := 0; ; i++ {
		if i%1024 == 0 && ctx.Err() != nil {
			return ctx.Err()
		}
		before := decoder.InputOffset()
		token, err := decoder.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			var syntax *xml.SyntaxError
			if errors.As(err, &syntax) && strings.Contains(syntax.Msg, "closed by") {
				marker := bytes.Index(raw[before:], []byte("</"))
				if marker >= 0 {
					at := before + int64(marker) + 2
					lineStart := bytes.LastIndexByte(raw[:at], '\n') + 1
					return fmt.Errorf("mismatched tag: line %d, column %d", syntax.Line, len([]rune(string(raw[lineStart:at]))))
				}
			}
			return err
		}
		switch token := token.(type) {
		case xml.StartElement:
			depth++
			if len(opened) > 0 && depth == opened[len(opened)-1].depth+1 {
				parent := &opened[len(opened)-1]
				parent.keys++
				if parent.preview >= 0 {
					row := &preview[parent.preview]
					if len(row.Times) < scenePreviewKeyframes && token.Name.Local == "keyframe" {
						for _, attr := range token.Attr {
							if attr.Name.Local == "time" {
								if seconds, err := strconv.ParseFloat(attr.Value, 64); err == nil && seconds >= 0 && !math.IsInf(seconds, 0) {
									row.Times = append(row.Times, seconds)
								}
								break
							}
						}
					}
				}
			}
			if depth == 1 {
				for _, attr := range token.Attr {
					recognized = recognized || strings.Contains(strings.ToLower(attr.Value), "timeline")
					if attr.Name.Local == "duration" {
						hasDuration, duration = true, attr.Value
					}
				}
			}
			if token.Name.Local == "interpolableGroup" {
				hasTrackNodes = true
			}
			if token.Name.Local != "interpolable" {
				continue
			}
			if len(opened) > 0 {
				return errors.New("Timeline 轨道嵌套无效")
			}
			hasTrackNodes = true
			var path, alias, id string
			var reference *string
			var disabled bool
			var hasPath bool
			for _, attr := range token.Attr {
				switch attr.Name.Local {
				case "guideObjectPath":
					path, hasPath = attr.Value, true
				case "alias":
					alias = attr.Value
				case "id":
					id = attr.Value
				case "objectIndex":
					value := attr.Value
					reference = &value
				case "enabled":
					disabled = strings.EqualFold(attr.Value, "false") || attr.Value == "0"
				}
			}
			index := -1
			if len(preview) < scenePreviewTracks {
				index = len(preview)
				name := upgradeFirst(alias, id, path, fmt.Sprintf("轨道 %d", index+1))
				name = strings.ToValidUTF8(name[:min(256, len(name))], "")
				preview = append(preview, sceneTimelineTrack{
					Name: name, ID: id, Path: path, Reference: reference, Disabled: disabled,
				})
			}
			opened = append(opened, track{depth: depth, preview: index,
				character: hasPath && !strings.Contains(strings.ToLower(path+" "+alias), "camera"),
				guide:     strings.Contains(id, "guideObject")})
		case xml.EndElement:
			if len(opened) > 0 && depth == opened[len(opened)-1].depth {
				closed := opened[len(opened)-1]
				opened = opened[:len(opened)-1]
				tracks++
				keys += closed.keys
				if closed.preview >= 0 {
					preview[closed.preview].Keyframes = closed.keys
				}
				if closed.keys >= 3 && closed.character {
					characterTracks++
				}
				if closed.keys >= 3 && closed.guide {
					guideTracks++
				}
			}
			depth--
		}
	}
	if !recognized && !(hasDuration && hasTrackNodes) {
		return nil
	}
	t.Present, t.Classification = true, "dynamic"
	t.Tracks, t.Keyframes, t.CharacterTracks, t.GuideTracks = tracks, keys, characterTracks, guideTracks
	t.previewTracks = preview
	if characterTracks >= 3 {
		t.Classification = "animation"
	} else if guideTracks >= 6 && (clues.movements >= 2 || clues.bodyParts >= 4) {
		t.Classification, t.Confidence = "animation", "medium"
	}
	if !hasDuration {
		t.Warnings = append(t.Warnings, "Timeline 未提供时长。")
	} else if seconds, err := strconv.ParseFloat(upgradeFirst(duration, "0"), 64); err == nil && seconds >= 0 && !math.IsInf(seconds, 0) {
		t.Duration, t.DurationKnown = seconds, true
	} else {
		t.Warnings = append(t.Warnings, "Timeline 时长无效。")
	}
	return nil
}

func (t SceneTimeline) summary() string {
	return fmt.Sprintf("分类：%s | Timeline：%s | 时长：%s | SFX：%s | 置信度：%s\n轨道 %d，关键帧 %d，角色运动轨道 %d，Studio 预设引用 %d",
		t.label(), sceneYesNo(t.Present), t.durationText(), sceneYesNo(t.SFX), t.confidenceText(), t.Tracks, t.Keyframes, t.CharacterTracks, t.Presets)
}

func (t SceneTimeline) label() string {
	return map[string]string{"static": "未使用 Timeline", "dynamic": "非角色动态", "animation": "角色动画", "unknown": "未知"}[t.Classification]
}

func (t SceneTimeline) confidenceText() string {
	return map[string]string{"high": "高", "medium": "中", "low": "低"}[t.Confidence]
}

func (t SceneTimeline) durationText() string {
	if !t.DurationKnown {
		return "-"
	}
	total := math.Floor(t.Duration)
	return fmt.Sprintf("%.0fm%02.0f", math.Floor(total/60), math.Mod(total, 60))
}

func sceneYesNo(value bool) string {
	if value {
		return "是"
	}
	return "否"
}
