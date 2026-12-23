package desktop

import (
	"maps"
	"math"
	"strconv"
)

const pushupID = "com.deathweasel.bepinex.pushup"

// Body sliders 4..13 are ordered by ChaFileBody. Never modify the decoded
// card or overwrite the character's own base with a coordinate's saved body.
var fitFields = [...]string{"Size", "VerticalPosition", "HorizontalAngle", "HorizontalPosition", "VerticalAngle", "Depth", "Roundness", "AreolaDepth", "NippleWidth", "NippleDepth", "Softness", "Weight"}

type modelFit struct {
	Source   string `json:"source"`
	Advanced bool   `json:"advanced"`
	Applied  bool   `json:"applied"`
}
type fitProfile struct {
	advanced bool
	shape    [12]float64
	basic    [5]float64
	flatten  bool
}

func fitValue(x *editorMP) (float64, bool) {
	if x == nil {
		return 0, false
	}
	switch x.value.(type) {
	case nil, bool, string, []byte:
		return 0, false
	}
	n, ok := modelNumber(x)
	return n, ok && n >= -10 && n <= 10
}
func fitRecord(data *editorMP, outfit int, layer string) (*fitProfile, bool) {
	var row *editorMP
	if outfit < 0 {
		row = unpackPreviewField(data.at("PushupCoordinate_" + layer + "Data"))
	} else {
		row = unpackPreviewField(data.at("Pushup_" + layer + "Data")).at(strconv.Itoa(outfit))
	}
	if row == nil || !row.at("EnablePushup").truth() {
		return nil, true
	}
	// An imported outfit uses the destination character's proportions.
	f := &fitProfile{advanced: outfit >= 0 && row.at("UseAdvanced").truth()}
	if f.advanced {
		for i, k := range fitFields {
			n, ok := fitValue(row.at(k))
			if !ok {
				return nil, false
			}
			f.shape[i] = n
		}
	} else {
		for i, k := range []string{"Firmness", "Lift", "PushTogether", "Squeeze", "CenterNipples"} {
			n, ok := fitValue(row.at(k))
			if !ok {
				return nil, false
			}
			f.basic[i] = n
		}
		f.flatten = row.at("FlattenNipples").truth()
	}
	return f, true
}

func applyOutfitFit(card *editorCard, outfit int, external *modelCoordinate, character modelFields, enabled bool) *modelFit {
	if card.game != "kk" || character["sex"] != 1 {
		return nil
	}
	source := card
	if external != nil {
		source = external.card
		outfit = -1
	}
	if source == nil {
		return nil
	}
	data := previewPlugin(source, pushupID)
	if data == nil {
		return nil
	}
	var top, inner *fitProfile
	for _, piece := range character["pieces"].([]modelFields) {
		if piece["role"] != "clothes" || piece["missingZipmod"] == true || piece["asset"] == "p_dummy" {
			continue
		}
		var valid bool
		switch piece["index"] {
		case 0:
			top, valid = fitRecord(data, outfit, "Top")
		case 2:
			inner, valid = fitRecord(data, outfit, "Bra")
		default:
			continue
		}
		if !valid {
			return &modelFit{Source: "参数不完整，沿用基础体型"}
		}
	}
	if top == nil && inner == nil {
		return nil
	}
	active, label := top, "上衣"
	if top == nil || (!top.advanced && inner != nil && inner.advanced) {
		active, label = inner, "内搭"
	} else if inner != nil && !top.advanced {
		label = "上衣和内搭"
		for i, n := range inner.basic {
			active.basic[i] = math.Max(active.basic[i], n)
		}
		active.flatten = top.flatten || inner.flatten
	}
	report := &modelFit{Source: label, Advanced: active.advanced}
	if !enabled {
		return report
	}
	body, _ := character["body"].(modelFields)
	shape, _ := body["shapeValueBody"].([]any)
	if len(shape) < 14 {
		return &modelFit{Source: "缺少体型参数"}
	}
	v := active.shape
	if !active.advanced {
		fields := append([]any(nil), shape[4:14]...)
		fields = append(fields, body["bustSoftness"], body["bustWeight"])
		for i, x := range fields {
			n, ok := fitValue(mpEditorValue(x))
			if !ok {
				return &modelFit{Source: "基础体型参数无效"}
			}
			v[i] = n
		}
		b := active.basic
		v[10] = math.Min(v[10], 1-b[0])
		v[1] = math.Max(v[1], b[1])
		v[2] = math.Min(v[2], 1-b[2])
		v[3] = math.Min(v[3], 1-b[2])
		v[4] += (.5 - v[4]) * b[4]
		depth := math.Min(v[5], 1-b[3])
		v[0] += (v[5] - depth) * .1
		v[5] = depth
		if active.flatten {
			v[7], v[9] = 0, 0
		}
	}
	next := maps.Clone(body)
	values := append([]any(nil), shape...)
	for i, n := range v[:10] {
		values[i+4] = n
	}
	next["shapeValueBody"], next["bustSoftness"], next["bustWeight"] = values, v[10], v[11]
	character["body"] = next
	report.Applied = true
	return report
}
