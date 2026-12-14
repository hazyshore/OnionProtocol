package desktop

import (
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"

	"github.com/google/uuid"
)

//go:embed editor_personality.json
var editorPersonalityData []byte

type EditorChoice struct {
	ID    int    `json:"id"`
	Label string `json:"label"`
}

var editorPersonality = func() map[string][]EditorChoice {
	var result map[string][]EditorChoice
	_ = json.Unmarshal(editorPersonalityData, &result)
	return result
}()

type EditorFields struct {
	Lastname    *string         `json:"lastname"`
	Firstname   *string         `json:"firstname"`
	Nickname    *string         `json:"nickname"`
	Comment     *string         `json:"comment"`
	Personality *int            `json:"personality"`
	Blood       *int            `json:"blood"`
	Club        *int            `json:"club"`
	BirthMonth  *int            `json:"birth_month"`
	BirthDay    *int            `json:"birth_day"`
	WeakPoint   *int            `json:"weak_point"`
	Answers     map[string]bool `json:"answers"`
	Attributes  map[string]bool `json:"attributes"`
	Denials     map[string]bool `json:"denials"`
	SkinEffects map[string]bool `json:"skinEffects"`
}

type EditorChange struct {
	Field  string `json:"field"`
	Before string `json:"before"`
	After  string `json:"after"`
}

var editorAnswerKeys = strings.Fields("animal eat cook exercise study fashionable blackCoffee spicy sweet")
var editorAttributeKeys = strings.Fields("hinnyo choroi dokusyo ukemi taida undo harapeko bitch ongaku friendly sinsyutu majime donkan mutturi kappatu kireizuki hitori likeGirls okute active info love talk nakama nonbiri lonely")
var editorDenialKeys = strings.Fields("kiss aibu anal massage notCondom")
var editorSkinKeys = strings.Fields("StretchedHymen HymenRegen FragileVag")
var editorKKConversionKeys = strings.Fields("hinnyo harapeko donkan choroi bitch mutturi dokusyo ongaku kappatu ukemi friendly kireizuki taida sinsyutu hitori undo majime likeGirls ExtendedSaveData")
var editorKKSConversionKeys = strings.Fields("harapeko choroi dokusyo ongaku okute friendly kireizuki sinsyutu hitori active majime info love talk nakama nonbiri hinnyo likeGirls bitch mutturi lonely ukemi undo ExtendedSaveData")
var editorLastNames = strings.Fields("lastname lastName familyName familyname")
var editorFirstNames = strings.Fields("firstname firstName givenName givenname")
var editorNicknames = strings.Fields("nickname nickName")
var editorComments = strings.Fields("comment Comment comments Comments memo description Desc")
var editorPersonalityKeys = strings.Fields("personality personalityId personalityID")
var editorBirthMonths = strings.Fields("birthMonth birth_month month")
var editorBirthDays = strings.Fields("birthDay birth_day day")

func editorSafeText(s string) string {
	s = strings.TrimSpace(s)
	if !utf8.ValidString(s) || utf8.RuneCountInString(s) > 240 || strings.ContainsAny(s, "\r\n\t�") {
		return ""
	}
	visible, punctuation, words := 0, 0, 0
	for _, r := range s {
		if unicode.In(r, unicode.Cc, unicode.Cs, unicode.Co) ||
			!(unicode.IsGraphic(r) || unicode.IsSpace(r) || unicode.Is(unicode.Cf, r)) {
			return ""
		}
		if !unicode.IsSpace(r) {
			visible++
		}
		if unicode.IsPunct(r) || unicode.IsSymbol(r) {
			punctuation++
		}
		if unicode.IsLetter(r) || unicode.IsNumber(r) || r >= 0x3040 && r <= 0x30ff || r >= 0x4e00 && r <= 0x9fff {
			words++
		}
	}
	if visible > 0 && punctuation*4 > visible*3 && words == 0 {
		return ""
	}
	return s
}
func editorReadText(p *editorMP, keys []string, allow bool) *string {
	var present bool
	for _, key := range keys {
		if v := p.at(key); v != nil {
			present = true
			if value := editorSafeText(editorScalarText(v)); value != "" {
				return &value
			}
		}
	}
	if allow || present {
		v := ""
		return &v
	}
	return nil
}
func editorScalarText(node *editorMP) string {
	if node == nil {
		return ""
	}
	switch v := node.value.(type) {
	case string:
		return v
	case []byte:
		if node.binary() != nil && utf8.Valid(v) {
			return string(v)
		}
	case bool:
		if v {
			return "True"
		}
		return "False"
	case int, int64, uint64, float32, float64:
		return fmt.Sprint(v)
	}
	return ""
}
func editorReadInt(p *editorMP, keys []string) *int {
	for _, key := range keys {
		if number, ok := p.at(key).integer(); ok {
			return &number
		}
	}
	return nil
}
func editorReadFlags(p *editorMP, keys []string) map[string]bool {
	flags := map[string]bool{}
	for _, key := range keys {
		if v := p.at(key); v != nil {
			flags[key] = v.truth()
		}
	}
	return flags
}
func (c *editorCard) skinEffects() []*editorMP {
	if kkex := c.block("KKEx"); kkex != nil {
		if data := kkex.data.at("Marco.SkinEffects"); data != nil {
			return data.items
		}
	}
	return nil
}
func (c *editorCard) fields() EditorFields {
	p := c.block("Parameter").data
	result := EditorFields{
		Lastname: editorReadText(p, editorLastNames, true), Firstname: editorReadText(p, editorFirstNames, true),
		Nickname: editorReadText(p, editorNicknames, true), Comment: editorReadText(p, editorComments, false),
		Personality: editorReadInt(p, editorPersonalityKeys), Blood: editorReadInt(p, []string{"bloodType"}), Club: editorReadInt(p, []string{"clubActivities"}),
		BirthMonth: editorReadInt(p, editorBirthMonths), BirthDay: editorReadInt(p, editorBirthDays), WeakPoint: editorReadInt(p, []string{"weakPoint"}),
		Answers: editorReadFlags(p.at("awnser"), editorAnswerKeys), Attributes: editorReadFlags(p.at("attribute"), editorAttributeKeys), Denials: editorReadFlags(p.at("denial"), editorDenialKeys),
		SkinEffects: map[string]bool{},
	}
	for _, plugin := range c.skinEffects() {
		for key, value := range editorReadFlags(plugin, editorSkinKeys) {
			result.SkinEffects[key] = value
		}
	}
	return result
}

func editorHasPersonality(game string, id int) bool {
	return slices.ContainsFunc(editorPersonality[game], func(choice EditorChoice) bool { return choice.ID == id })
}

func (c *editorCard) edit(fields EditorFields) ([]EditorChange, error) {
	report := []EditorChange{}
	p := c.block("Parameter")
	beforeMonth := editorReadInt(p.data, editorBirthMonths)
	beforeDay := editorReadInt(p.data, editorBirthDays)
	set := func(block *editorBlock, data *editorMP, label string, keys []string, value any, create bool) {
		key, old := data.find(keys...)
		if key == "" {
			if !create {
				return
			}
			key = keys[0]
		}
		if old.scalarEqual(value) {
			return
		}
		before := ""
		if old != nil {
			if text, ok := old.value.(string); ok {
				before = text
			} else {
				before = fmt.Sprint(old.value)
			}
		}
		after := fmt.Sprint(value)
		if flag, ok := value.(bool); ok {
			after = "否"
			if flag {
				after = "是"
			}
			before = "否"
			if old.truth() {
				before = "是"
			}
		}
		report = append(report, EditorChange{label, before, after})
		data.set(key, mpEditorValue(value))
		block.changed = true
	}
	for _, edit := range []struct {
		label  string
		keys   []string
		value  *string
		create bool
	}{
		{"姓", editorLastNames, fields.Lastname, true}, {"名", editorFirstNames, fields.Firstname, true}, {"昵称", editorNicknames, fields.Nickname, true},
		{"备注", editorComments, fields.Comment, false},
	} {
		if edit.value == nil {
			continue
		}
		if len(*edit.value) > 4096 {
			return nil, fmt.Errorf("%s太长", edit.label)
		}
		set(p, p.data, edit.label, edit.keys, editorSafeText(*edit.value), edit.create)
	}
	if fields.Personality != nil {
		_, old := p.data.find(editorPersonalityKeys...)
		if !old.scalarEqual(*fields.Personality) && !editorHasPersonality(c.game, *fields.Personality) {
			return nil, errors.New("该性格不适用于当前游戏")
		}
		set(p, p.data, "性格", editorPersonalityKeys, *fields.Personality, true)
	}
	for _, edit := range []struct {
		label    string
		keys     []string
		value    *int
		min, max int
		create   bool
	}{
		{"出生月", editorBirthMonths, fields.BirthMonth, 0, 12, true}, {"出生日", editorBirthDays, fields.BirthDay, 0, 31, true},
		{"血型", []string{"bloodType"}, fields.Blood, 0, 3, false}, {"社团", []string{"clubActivities"}, fields.Club, 0, 64, false},
		{"敏感部位", []string{"weakPoint"}, fields.WeakPoint, -1, 64, false},
	} {
		if edit.value == nil {
			continue
		}
		if *edit.value < edit.min || *edit.value > edit.max {
			return nil, fmt.Errorf("%s超出有效范围", edit.label)
		}
		set(p, p.data, edit.label, edit.keys, *edit.value, edit.create)
	}
	for _, group := range []struct {
		key, label, labels string
		allowed            []string
		flags              map[string]bool
	}{
		{"awnser", "提问", "answers", editorAnswerKeys, fields.Answers},
		{"attribute", "特点", "attributes", editorAttributeKeys, fields.Attributes},
		{"denial", "H相关", "denials", editorDenialKeys, fields.Denials},
	} {
		target := p.data.at(group.key)
		if target == nil || target.kind != 'm' {
			continue
		}
		for _, key := range group.allowed {
			if value, ok := group.flags[key]; ok {
				set(p, target, group.label+"："+editorLabels[group.labels][key], []string{key}, value, false)
			}
		}
	}
	for _, data := range c.skinEffects() {
		if data.kind != 'm' {
			continue
		}
		for _, key := range editorSkinKeys {
			if value, ok := fields.SkinEffects[key]; ok {
				set(c.block("KKEx"), data, "H插件："+editorLabels["skinEffects"][key], []string{key}, value, false)
			}
		}
	}
	formatted := make([]EditorChange, 0, len(report))
	birthday := false
	toNumber := func(value string) *int {
		number, err := strconv.Atoi(value)
		if err != nil {
			return nil
		}
		return &number
	}
	date := func(m, d *int) string {
		text := editorBirthday(editorIntOr(m, 0), editorIntOr(d, 0))
		if text == "" {
			return "未设置"
		}
		return text
	}
	for _, row := range report {
		switch row.Field {
		case "出生月", "出生日":
			if !birthday {
				birthday = true
				formatted = append(formatted, EditorChange{"生日", date(beforeMonth, beforeDay), date(editorReadInt(p.data, editorBirthMonths), editorReadInt(p.data, editorBirthDays))})
			}
			continue
		case "性格":
			if name := editorPersonalityName(c.game, toNumber(row.Before)); name != "" {
				row.Before = name
			}
			if name := editorPersonalityName(c.game, toNumber(row.After)); name != "" {
				row.After = name
			}
		case "血型", "社团", "敏感部位":
			group := map[string]string{"血型": "blood", "社团": "club", "敏感部位": "weakPoint"}[row.Field]
			row.Before = editorOptionName(group, row.Field, toNumber(row.Before), false)
			row.After = editorOptionName(group, row.Field, toNumber(row.After), false)
		case "备注":
			row.Field = "备注（仅原卡存在备注字段时写回）"
		}
		if row.Before != row.After {
			formatted = append(formatted, row)
		}
	}
	return formatted, nil
}

func editorGameLabel(game string) string {
	if game == "kks" {
		return "KKS / Koikatsu Sunshine"
	}
	return "KK / Koikatu"
}

func (c *editorCard) convert(target string) ([]EditorChange, error) {
	if c.truncated {
		return nil, errEditorTruncated
	}
	if target != "kk" && target != "kks" {
		return nil, errors.New("请选择 KK 或 KKS")
	}
	if c.game == target {
		return nil, errors.New("当前卡片已是目标游戏")
	}
	changes := []EditorChange{}
	change := func(key, before, after string) { changes = append(changes, EditorChange{key, before, after}) }
	sourceVer, targetVer := "0.0.5", "0.0.6"
	header := c.header
	if target == "kk" {
		sourceVer, targetVer = targetVer, sourceVer
		c.header = strings.Replace(c.header, "KoiKatuCharaSun", "KoiKatuChara", 1)
	} else {
		for _, marker := range []string{"KoiKatuCharaSP", "KoiKatuCharaS", "KoiKatuChara"} {
			if strings.Contains(c.header, marker) {
				c.header = strings.Replace(c.header, marker, "KoiKatuCharaSun", 1)
				break
			}
		}
	}
	change("Header", header, c.header)
	if c.version == sourceVer {
		change("版本", sourceVer, targetVer)
		c.version = targetVer
	}
	p := c.block("Parameter")
	if p.version == sourceVer {
		p.version = targetVer
		change("Parameter 块版本", sourceVer, targetVer)
	}
	if p.data.at("version").text() == sourceVer {
		p.data.set("version", mpEditorValue(targetVer))
		p.changed = true
		change("Parameter.version", sourceVer, targetVer)
	}
	if key, item := p.data.find(editorPersonalityKeys...); item != nil {
		if id, ok := item.integer(); ok && !editorHasPersonality(target, id) {
			p.data.set(key, mpEditorValue(0))
			p.changed = true
			change("目标版本不支持的性格", strconv.Itoa(id), "0")
		}
	}
	if attributes := p.data.at("attribute"); attributes != nil && attributes.kind == 'm' {
		keys := editorKKSConversionKeys
		if target == "kk" {
			keys = editorKKConversionKeys
		}
		result := mpEditorMap()
		for _, key := range keys {
			if key == "ExtendedSaveData" {
				result.set(key, attributes.at(key))
			} else {
				result.set(key, mpEditorValue(attributes.at(key).truth()))
			}
		}
		p.data.set("attribute", result)
		p.changed = true
		change("角色特点", strings.ToUpper(c.game), strings.ToUpper(target))
	}
	if target == "kks" {
		if p.data.at("interest") == nil {
			interest := mpEditorMap()
			interest.set("answer", &editorMP{kind: 'a', items: []*editorMP{mpEditorValue(-1), mpEditorValue(-1)}})
			interest.set("ExtendedSaveData", nil)
			p.data.set("interest", interest)
			p.changed = true
			change("interest", "缺少", "新增默认值")
		}
		if c.block("About") == nil {
			about := mpEditorMap()
			about.set("version", mpEditorValue("0.0.0"))
			about.set("language", mpEditorValue(0))
			seed := fmt.Sprintf("%s|%s|%d|%s", c.header, c.version, c.product, c.path)
			about.set("userID", mpEditorValue(uuid.NewSHA1(uuid.NameSpaceURL, []byte(seed+"|about-user")).String()))
			about.set("dataID", mpEditorValue(uuid.NewSHA1(uuid.NameSpaceURL, []byte(seed+"|about-data")).String()))
			about.set("ExtendedSaveData", nil)
			c.add("About", "0.0.0", about)
			change("About", "缺少", "新增")
		}
	} else {
		if p.data.at("interest") != nil {
			p.data.remove("interest")
			p.changed = true
			change("interest", "存在", "移除")
		}
		if b := c.block("About"); b != nil {
			b.removed = true
			change("About", "存在", "移除")
		}
	}
	c.game = target
	return changes, nil
}
