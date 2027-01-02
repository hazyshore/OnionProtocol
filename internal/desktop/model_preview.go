package desktop

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"

	"github.com/wailsapp/wails/v2/pkg/runtime"
	"golang.org/x/sys/windows"
)

type modelOpening struct {
	id, game, root, path string
	done                 <-chan struct{}
}

type modelPreview struct {
	sync.Mutex
	kkIndex, kksIndex       previewModIndex
	kklt                    kkltCache
	cancel                  context.CancelFunc
	id, root                string
	sourcePath, sourceToken string
	sculpt                  *sculptRequest
	sculptPose              json.RawMessage
	sampler                 modelSession
	unityInfo               ModelInfo
	unityToken              string
	unityTop                modelFields
	outfit                  int
	pending                 string
	opening                 *modelOpening
	packet                  []byte
	portrait                []byte
	maker                   []byte
	objGeometry             []byte
	emblemBundle            string
	materials               modelMaterialSet
	states                  map[string]bool
	motionBindings          []uint32
	library                 externalMotions
	mmd                     map[string][]mmdMedia
	// Optional in-process benchmark observer. Never receives paths or card data.
	observe  func(string)
	session  modelSession
	wardrobe *outfitPlan
}

type ModelInfo struct {
	KKLTVersion       string                         `json:"kkltVersion"`
	Sculpt            modelFields                    `json:"sculpt,omitempty"`
	Heel              *previewHeel                   `json:"heel,omitempty"`
	Compatibility     modelCompatibility             `json:"compatibility"`
	ID                string                         `json:"id"`
	Game              string                         `json:"game"`
	SourceGame        string                         `json:"sourceGame,omitempty"`
	Title             string                         `json:"title"`
	Outfits           int                            `json:"outfits"`
	OutfitNames       []string                       `json:"outfitNames"`
	EditableTrial     bool                           `json:"editableTrial,omitempty"`
	TrialName         string                         `json:"trialName,omitempty"`
	TrialHair         []int                          `json:"trialHair,omitempty"`
	TrialHeadwear     []int                          `json:"trialHeadwear,omitempty"`
	Outfit            int                            `json:"outfit"`
	SavedOutfit       int                            `json:"savedOutfit"`
	Shoes             int                            `json:"shoes"`
	HasShoeChoice     bool                           `json:"hasShoeChoice"`
	MaterialSlots     map[string]previewMaterialSlot `json:"materialSlots,omitempty"`
	ClothingUnlocked  bool                           `json:"clothingUnlocked,omitempty"`
	LocalTextures     *ModelLocalTextures            `json:"localTextures,omitempty"`
	UnresolvedMods    previewModReport               `json:"unresolvedMods,omitempty"`
	HairColors        []any                          `json:"hairColors"`
	HairTints         []ModelHairTint                `json:"hairTints"`
	AccessoryTints    map[int][]float64              `json:"accessoryTints,omitempty"`
	EmptyPupils       map[string]bool                `json:"emptyPupils,omitempty"`
	Notes             []string                       `json:"notes"`
	Emblem            string                         `json:"emblem,omitempty"`
	HasPortrait       bool                           `json:"hasPortrait"`
	Maker             []makerSurface                 `json:"maker,omitempty"`
	StockHead         bool                           `json:"stockHead,omitempty"`
	HiddenHead        bool                           `json:"hiddenHead,omitempty"`
	EyesOpen          float64                        `json:"eyesOpen"`
	BlushRate         float64                        `json:"blushRate"`
	EyesLook          int                            `json:"eyesLook"`
	Blink             bool                           `json:"blink"`
	HideEyeHighlight  bool                           `json:"hideEyeHighlight"`
	HasMaterialEdits  bool                           `json:"hasMaterialEdits"`
	Overlays          map[string]string              `json:"overlays,omitempty"`
	RecoveredEyes     []previewEyeController         `json:"recoveredEyes,omitempty"`
	ObjImport         *ObjImportInfo                 `json:"objImport,omitempty"`
	Selector          *ModelSelectorInfo             `json:"selector,omitempty"`
	Graphics          *ModelGraphics                 `json:"graphics,omitempty"`
	Plugins           []modelPluginEntry             `json:"plugins,omitempty"`
	HairAccessories   map[int]modelHairAccessory     `json:"hairAccessories,omitempty"`
	AccessoryBindings []accessoryBinding             `json:"accessoryBindings,omitempty"`
	BoneCount         int                            `json:"boneCount"`
	BoneFallback      bool                           `json:"boneFallback"`
}

type ModelHairTint struct {
	Root    any `json:"root"`
	Tip     any `json:"tip"`
	Outline any `json:"outline"`
}

type modelFields = map[string]any

// Composite tops share a four-channel palette. The third sub-part
// (tie or bow) uses the fourth entry as its first dye.
func modelClothesColors(category int, fields modelFields) []any {
	colors, _ := fields["colorInfo"].([]any)
	if (category == 202 || category == 212) && len(colors) >= 4 {
		return []any{colors[3], colors[1], colors[2]}
	}
	return colors
}

// The stock mt_emblem tables use different bundles in KK and KKS.
func modelEmblem(game string, id int) (string, string) {
	bundle, texture := 0, id-1
	switch {
	case id >= 1 && id <= 23:
	case id >= 24 && id <= 27:
		bundle = 6
	case id == 29 || id == 30:
		bundle, texture = 8, 57-id
	case id >= 200 && id <= 221:
		bundle, texture = 50, id-171
	case game == "kks" && id == 300:
		texture = 51
	case game == "kks" && (id == 301 || id == 302):
		bundle, texture = 30, id-249
	case game == "kks" && id == 703:
		bundle, texture = 70, 54
	default:
		return "", ""
	}
	if game == "kks" && id < 300 {
		bundle = 0
	}
	return fmt.Sprintf("mt_emblem_%02d.unity3d", bundle), fmt.Sprintf("emblem_%02d", texture)
}

func modelCharacter(card *editorCard, outfit int) (modelFields, int, error) {
	return modelCharacterWearing(card, outfit, nil)
}

func modelCharacterWearing(card *editorCard, outfit int, external *modelCoordinate) (modelFields, int, error) {
	bad := errors.New("角色卡的脸型、身体、发型或服装数据不完整")
	sex, ok := card.block("Parameter").data.at("sex").integer()
	custom, coordinate := card.block("Custom"), card.block("Coordinate")
	if card.truncated || !ok || (sex != 0 && sex != 1) || custom == nil || coordinate == nil {
		return nil, 0, bad
	}
	parts := editorChunks(custom.raw, 64)
	if len(parts) < 3 {
		return nil, 0, bad
	}
	face, body, hair := parts[0], parts[1], parts[2]
	raw, err := decodeEditorMP(coordinate.raw)
	if err != nil {
		return nil, 0, bad
	}
	sets := editorCoordinateSets(raw)
	if outfit < 0 || outfit >= len(sets) {
		return nil, 0, errors.New("角色卡中没有这套服装")
	}
	selection := sets[outfit]
	if external != nil {
		selection = external.parts
	}
	clothes := editorCoordinateSegment(selection, 0)
	accessories := editorCoordinateSegment(selection, 1)
	head, ok := face.at("headId").integer()
	if !ok || hair.at("parts") == nil || clothes.at("parts") == nil {
		return nil, 0, bad
	}
	var pieces []modelFields
	addPiece := func(role string, index, category, id int, saved modelFields) {
		piece := modelFields{"role": role, "index": index, "categoryNo": category, "slot": id, "fields": saved}
		if role == "accessory" {
			// Preserve the card's attachment bone and both transform rows for
			// accessories that replace hair or other parts of the model.
			piece["native"] = saved
			if previewClothesAccessory(category) {
				piece["clothesToAccessory"] = true
			} else if category >= 101 && category <= 104 {
				piece["hairToAccessory"] = true
			}
		}
		if role == "clothes" || role == "clothesPart" {
			slot := index
			if role == "clothesPart" {
				// The parent top selects the mask family. Sub-parts keep their
				// own index for mesh selection and share the top's dye slot.
				piece["topKind"] = 1 + (category-200)/10
				slot = 0
			}
			if colors := modelClothesColors(category, saved); len(colors) > 0 {
				piece["cardMaterialSnapshot"] = modelFields{"fields": modelFields{}, "cardId": card.token,
					"coordinate": outfit, "name": filepath.Base(card.path), "slot": slot, "kind": "clothes", "clothesColors": colors}
			}
		}
		pieces = append(pieces, piece)
	}
	add := func(role string, index, category, id int, fields *editorMP) {
		addPiece(role, index, category, id, editorKKExMap(fields, 0))
	}
	add("head", 0, 100, head, face)
	for i, part := range hair.at("parts").items {
		if n, _ := part.at("id").integer(); i < 4 && n > 0 {
			add("hair", i, 101+i, n, part)
		}
	}
	for i, part := range clothes.at("parts").items {
		n, _ := part.at("id").integer()
		if i > 8 || n <= 0 {
			continue
		}
		if i == 0 && (n == 1 || n == 2) && clothes.at("subPartsId") != nil {
			add("clothes", 0, 105, n, part)
			for j, sub := range clothes.at("subPartsId").items {
				if q, valid := sub.integer(); valid && j < 3 && q >= 0 {
					add("clothesPart", j, 200+10*(n-1)+j, q, part)
				}
			}
		} else {
			add("clothes", i, 105+min(i, 7), n, part)
		}
	}
	addAccessories := func(accessories *editorMP, source *editorCard, coord int) map[int]bool {
		occupied := map[int]bool{}
		if list := accessories.at("parts"); list != nil {
			for i, part := range list.items {
				kind, _ := part.at("type").integer()
				if id, valid := part.at("id").integer(); valid && previewAccessoryType(kind) && id >= 0 && i < previewSlotLimit {
					add("accessory", i, kind, id, part)
					occupied[i] = true
				}
			}
		}
		for _, slot := range moreAccessoryParts(source, coord) {
			if !occupied[slot.index] {
				addPiece("accessory", slot.index, slot.kind, slot.id, slot.fields)
				occupied[slot.index] = true
			}
		}
		return occupied
	}
	if external == nil {
		addAccessories(accessories, card, outfit)
	} else {
		used := addAccessories(accessories, external.card, -1)
		end := len(pieces)
		addAccessories(editorCoordinateSegment(sets[outfit], 1), card, outfit)
		external.hair, external.slots = trialHair(pieces[end:], used)
		pieces = pieces[:end:end]
	}
	game := strings.ToUpper(card.game)
	return modelFields{
		"id": card.token, "game": game, "assetGame": game, "kind": "character", "sex": sex, "coordinate": outfit,
		"face": editorKKExMap(face, 0), "body": editorKKExMap(body, 0),
		"hair": editorKKExMap(hair, 0), "clothes": editorKKExMap(clothes, 0), "pieces": pieces,
		// Compose game assets first. MaterialEditor overrides bind to the resulting meshes.
		"cardMaterialSnapshot": modelFields{"fields": modelFields{}, "cardId": card.token, "coordinate": outfit,
			"name": filepath.Base(card.path), "slot": outfit, "kind": "character"},
	}, len(sets), nil
}

// No Head is an installed head replacement with an empty renderer, for
// outfits that supply their own helmet. Never infer this from a missing mod.
func previewHidesHead(pieces []modelFields) bool {
	for _, p := range pieces {
		path, _ := p["path"].(string)
		if p["role"] == "head" && p["guid"] == "deathweasel.nohead" && p["categoryNo"] == 100 && p["slot"] == 1 && p["asset"] == "p_cf_head_00" && path != "" && p["missingZipmod"] != true {
			return true
		}
	}
	return false
}

// Only used after the independent reader rejects the number of parts.
// Keep the complete head, hair, outfit and any clothing converted into
// accessories. Never truncate the card itself or renumber retained slots.
func boundedPreview(character modelFields, limit int) (modelFields, int) {
	parts := character["pieces"].([]modelFields)
	if len(parts) <= limit {
		return character, 0
	}
	required := func(p modelFields) bool {
		if p["role"] != "accessory" || p["clothesToAccessory"] == true || p["hairToAccessory"] == true {
			return true
		}
		name := strings.ToLower(fmt.Sprint(p["asset"]))
		return strings.Contains(name, "hair") || strings.Contains(name, "bangs")
	}
	extra := limit
	for _, p := range parts {
		if required(p) {
			extra--
		}
	}
	if extra < 0 {
		return character, 0
	}
	pieces := make([]modelFields, 0, limit)
	for _, p := range parts {
		if !required(p) {
			if extra == 0 {
				continue
			}
			extra--
		}
		pieces = append(pieces, p)
	}
	out := maps.Clone(character)
	out["pieces"] = pieces
	return out, len(parts) - len(pieces)
}

func (a *App) ModelStop() {
	a.ModelCloseCover("")
	a.unity.pool.clear()
	a.unity.scenes.clear()
	m := &a.model
	m.Lock()
	defer m.Unlock()
	if m.cancel != nil {
		m.cancel()
	}
	m.cancel = nil
	m.stopPreload()
	m.wardrobe = nil
	m.session.clear()
	m.packet = nil
	m.portrait = nil
	m.maker = nil
	m.objGeometry = nil
	m.emblemBundle = ""
	m.materials = modelMaterialSet{}
	m.states = nil
	m.motionBindings = nil
	m.library.clear()
	m.mmd = nil
	m.id = ""
	m.pending = ""
	m.opening = nil
	m.root = ""
	m.sourcePath, m.sourceToken = "", ""
	m.sculpt = nil
	m.sculptPose = nil
	m.sampler.clear()
	m.unityInfo, m.unityToken, m.unityTop = ModelInfo{}, "", nil
}

func (a *App) ModelOpen(path string, outfit int) (ModelInfo, error) {
	return a.ModelOpenWithShoes(path, outfit, -1)
}

func (a *App) ModelOpenWithShoes(path string, outfit, shoes int) (ModelInfo, error) {
	return a.ModelTryOn(path, outfit, shoes, "")
}

func (a *App) ModelTryOn(path string, outfit, shoes int, coordinatePath string) (ModelInfo, error) {
	return a.ModelPreviewWithBones(path, outfit, shoes, coordinatePath, true)
}

// ABMX runs before the worker builds the rig. Other preview adapters
// can be toggled from the same packet without reloading game resources.
func (a *App) ModelPreviewWithBones(path string, outfit, shoes int, coordinatePath string, useBones bool) (ModelInfo, error) {
	return a.ModelPreviewWithAdapters(path, outfit, shoes, coordinatePath, useBones, true)
}

func (a *App) ModelPreviewWithAdapters(path string, outfit, shoes int, coordinatePath string, useBones, useFit bool) (ModelInfo, error) {
	return a.previewSculpt(path, outfit, shoes, coordinatePath, useBones, useFit, nil)
}

func (a *App) previewSculpt(path string, outfit, shoes int, coordinatePath string, useBones, useFit bool, sculpt *sculptRequest) (ModelInfo, error) {
	var info ModelInfo
	if shoes < -1 || shoes > 1 {
		return info, errors.New("鞋类选项无效")
	}
	if !a.ModelRuntimeReady() {
		return info, errors.New("内置角色解析器不完整，请重新解压完整版本")
	}
	m := &a.model
	m.Lock()
	if m.cancel != nil {
		m.cancel()
	}
	ctx, cancel := context.WithCancel(context.Background())
	id := rand.Text()
	m.pending, m.cancel = id, cancel
	m.opening = nil
	join := m.takePreload(path, outfit, shoes, coordinatePath, useBones, useFit)
	mark := m.observe
	m.Unlock()
	defer func() {
		cancel()
		m.Lock()
		if m.pending == id {
			m.pending = ""
		}
		if m.opening != nil && m.opening.id == id {
			m.opening = nil
		}
		m.Unlock()
	}()
	if join != nil {
		select {
		case <-join.done:
		case <-ctx.Done():
			join.cancel()
			return info, ctx.Err()
		}
	}
	if mark == nil {
		mark = func(string) {}
	}
	return a.readModelOutfit(ctx, id, path, outfit, shoes, coordinatePath, useBones, useFit, mark, nil, sculpt)
}

// Preloads use exactly the foreground request, including Mod resolution and
// retry rules, but may only populate the reader cache, never the live model.
func (a *App) readModelOutfit(ctx context.Context, id, path string, outfit, shoes int, coordinatePath string, useBones, useFit bool, mark func(string), warm *outfitJob, sculpt *sculptRequest) (ModelInfo, error) {
	var info ModelInfo
	m := &a.model
	card, err := readEditorCard(path)
	mark("card")
	if err != nil {
		return info, err
	}
	if ctx.Err() != nil || warm != nil && card.token != warm.group.token {
		return info, context.Canceled
	}
	if card.truncated {
		return info, errors.New("角色卡数据被截断，无法预览。请重新获取完整的 PNG 原卡。")
	}
	sourceGame := card.game
	game, root, err := a.previewInstallation(sourceGame)
	if err != nil {
		return info, err
	}
	card.meRoot = root
	saved := 0
	if status := card.block("Status"); status != nil {
		saved, _ = status.data.at("coordinateType").integer()
		if n, ok := status.data.at("shoesType").integer(); ok && shoes < 0 && (n == 0 || n == 1) {
			shoes = n
		}
	}
	if shoes < 0 {
		shoes = 1
	}
	automatic := outfit == -1 || outfit == -2
	outfit = previewOutfitIndex(sourceGame, outfit, saved)
	var effects *modelCoordinate
	if err := sculpt.applyWithTrial(card, outfit, &effects); err != nil {
		return info, err
	}
	// Keep the source token and original outfit indices. Only this private
	// view resolves assets, shaders, motions and plugins in the target game.
	source := card
	if game != sourceGame {
		view := *source
		view.game = game
		card = &view
	}
	var external *modelCoordinate
	if coordinatePath != "" {
		budget := int64(editorMaxCardBytes)
		external, err = loadCoordinateSource(coordinatePath, card.game, &budget)
		effects = external
		if err != nil {
			return info, err
		}
	}
	character, count, err := modelCharacterWearing(card, outfit, external)
	if err != nil && automatic && outfit != 0 {
		outfit = 0
		character, count, err = modelCharacterWearing(card, outfit, external)
	}
	if err != nil {
		return info, err
	}
	if saved < 0 || saved >= count {
		saved = 0
	}
	poseSettings := modelFields{"shoesType": shoes}
	if status := card.block("Status"); status != nil && status.data != nil {
		for _, field := range []string{"eyesPtn", "eyesLookPtn"} {
			if n, ok := status.data.at(field).integer(); ok && n >= 0 && n < 65536 {
				poseSettings[field] = n
			}
		}
		if n, ok := status.data.at("eyebrowPtn").integer(); ok && n >= 0 && n < 256 {
			poseSettings["eyebrowPtn"] = n
		}
		if value := status.data.at("eyebrowOpenMax"); value != nil {
			if f, ok := editorSnapshot(value, 0).(float64); ok && f >= 0 && f <= 1 {
				poseSettings["eyebrowOpenMax"] = f
			} else if n, ok := value.integer(); ok && (n == 0 || n == 1) {
				poseSettings["eyebrowOpenMax"] = n
			}
		}
	}
	character["status"] = poseSettings
	compat := readModelCompatibility(card, outfit, effects, character)
	if card.game == "kk" {
		if st, e := os.Lstat(filepath.Join(root, "BepInEx", "plugins", "IllusionFixes", "KK_Fix_HairShadows.dll")); e == nil && st.Mode().IsRegular() {
			compat.HairShadows = true
		}
	}
	// Request the actual prefab's controller IDs and curves while its tree
	// is loaded. This also covers KKS, stock parts and indexed external mods.
	var physicsSlots []int
	for _, edit := range compat.AccessoryPhysics {
		physicsSlots = append(physicsSlots, edit.Slot)
	}
	for _, edit := range compat.Dynamics {
		if edit.Slot >= 0 {
			physicsSlots = append(physicsSlots, edit.Slot)
		}
	}
	if len(physicsSlots) > 0 {
		character["physicsSlots"] = physicsSlots
	}
	mark("character")
	var cardFeed []byte
	if warm == nil && sculpt == nil && external == nil && ctx.Err() == nil {
		var stream string
		// Only the desktop viewer can request a player. This event carries no
		// model data. The session waits for publication of this exact card.
		if a.ctx != nil && !modelMemoryPressure() {
			m.Lock()
			first := m.id == "" && m.pending == id
			if first {
				m.opening = &modelOpening{id: id, game: card.game, root: root, path: card.path, done: ctx.Done()}
			}
			m.Unlock()
			if first {
				stream = id
			}
		}
		if stream != "" {
			if view, release := newCardFeed(stream); view != nil {
				defer release()
				cardFeed = view
			}
			runtime.EventsEmit(a.ctx, "onion:model-opening", path, id, card.game)
		}
		if h := m.session.prime(ctx, a.modelRuntimeDir(), stream); h != 0 {
			defer windows.CloseHandle(h)
		}
	}
	unresolved := previewModReport{}
	local := &localME{root: root}
	materials, notes := a.resolveTryOn(ctx, card, character, outfit, external, unresolved, cardFeed, local)
	local.files = nil
	for _, piece := range character["pieces"].([]modelFields) {
		if piece["role"] == "head" && len(materials.headTargets) != 0 {
			piece["headTargets"] = materials.headTargets
			break
		}
	}
	mark("mods")
	if ctx.Err() != nil {
		return info, ctx.Err()
	}
	// A preloaded outfit must use the same skin inputs and cache key as
	// an ordinary open, even when two outfits reuse the same meshes.
	if warm != nil {
		materials.readOverlays(card, outfit, true)
	} else if cardFeed == nil {
		materials.addOverlays(card, outfit)
	}
	if layers := materials.skinUnderlays(); layers != nil {
		character["skinUnderlays"] = layers
	}
	baseBody := character["body"]
	compat.Fit = applyOutfitFit(card, outfit, effects, character, useFit)
	boneCount, boneFallback := 0, false
	bones, boneErr := modelWearingBones(card, outfit, effects)
	if boneErr != nil {
		notes = append(notes, boneErr.Error()+"，已略过不可用的骨骼设置")
	}
	if len(bones) == 0 && boneErr != nil {
		boneFallback = true
	} else if len(bones) > 0 {
		boneCount = len(bones)
		if useBones {
			character["boneModifiers"] = bones
		}
	}
	var objInfo *ObjImportInfo
	var geometry []byte
	var objNotes []string
	if effects != nil {
		objInfo, geometry, objNotes = readObjImport(effects.card, -1, count)
	} else if warm == nil {
		objInfo, geometry, objNotes = readObjImport(card, outfit, count)
	}
	mark("extras")
	inventory := a.PluginInventory(card.game)
	character["sliderUnlocker"] = modelSliderUnlocker(root, card.game, inventory)
	var sculptData modelFields
	if warm == nil && sculpt == nil {
		sculptData = sculptBase(card, outfit)
		if external != nil && sculptData != nil {
			var trial *trialEdit
			trial, err = newTrialEdit(sculptData, external, coordinatePath)
			if err != nil {
				sculptData = nil
				notes = append(notes, "试穿仅预览 · "+err.Error())
			} else {
				sculpt = &sculptRequest{token: card.token, trial: trial}
			}
		}
		if sculptData != nil {
			sculptData["unlocked"] = character["sliderUnlocker"]
		}
	}
	mark("inventory")
	var plugins []modelPluginEntry
	var hairAccessories map[int]modelHairAccessory
	var selector *ModelSelectorInfo
	if warm == nil {
		plugins = modelPluginEntries(card, effects, inventory)
		hairCard, hairOutfit := card, outfit
		if external != nil {
			hairCard, hairOutfit = external.card, -1
		}
		hairAccessories = modelHairAccessories(hairCard, hairOutfit)
		if external != nil && len(external.slots) > 0 {
			if hairAccessories == nil {
				hairAccessories = map[int]modelHairAccessory{}
			}
			for slot, hair := range modelHairAccessories(card, outfit) {
				if dest, ok := external.slots[slot]; ok {
					hairAccessories[dest] = hair
				}
			}
		}
		selector = a.modelSelector(ctx, card, inventory, character["sex"].(int))
	}
	if objInfo != nil {
		objInfo.Plugin = objImportPluginStatus(inventory)
		notes = append(notes, objNotes...)
	}
	var colors []any
	var tints []ModelHairTint
	var emblemBundle, emblem string
	hasShoes := false
	for _, piece := range character["pieces"].([]modelFields) {
		if piece["role"] == "clothes" && piece["categoryNo"] == 112 {
			hasShoes = true
			if sculpt != nil {
				if _, ok := sculpt.shoeColors[piece["index"].(int)]; ok {
					piece["shoeDefaults"] = true
				}
			}
		}
		if piece["role"] == "clothes" && piece["index"] == 0 {
			id, ok := mpEditorValue(piece["fields"].(modelFields)["emblemeId"]).integer()
			if ok {
				emblemBundle, emblem = modelEmblem(card.game, id)
			}
		}
		if piece["role"] == "hair" {
			index := piece["index"].(int)
			for len(colors) <= index {
				colors = append(colors, nil)
				tints = append(tints, ModelHairTint{})
			}
			fields := piece["fields"].(modelFields)
			colors[index] = fields["baseColor"]
			tints[index] = ModelHairTint{Root: fields["startColor"], Tip: fields["endColor"], Outline: fields["outlineColor"]}
		}
	}
	mark("plugins")
	if ctx.Err() != nil {
		return info, ctx.Err()
	}
	graphics := readModelGraphics(root, card.game)
	modRoot := a.repository.configuredPath(card.game + "_mods")
	if modRoot == "" {
		modRoot = filepath.Join(root, "mods")
	}
	if installed, e := a.previewMods(ctx, card.game, modRoot); e == nil && installed != nil && len(installed.rampSources) > 0 {
		character["rampSources"] = installed.rampSources
	}
	if graphics != nil {
		character["graphics"] = graphics
	}
	var selectedSlots map[string]previewMaterialSlot
	loadPreview := func() ([]byte, []string, error) {
		return a.loadModelPacket(ctx, root, character, notes, mark, &selectedSlots, unresolved, game != sourceGame)
	}
	packet, notes, err := loadPreview()
	if err != nil && ctx.Err() == nil && strings.Contains(err.Error(), "衣装部件数量超过预览预算") {
		if limited, omitted := boundedPreview(character, 128); omitted > 0 {
			character = limited
			notes = append(notes, fmt.Sprintf("超过读取预算，预览已略过 %d 个附加饰品。原卡保留全部槽位。", omitted))
			packet, notes, err = loadPreview()
		}
	}
	if err != nil && ctx.Err() == nil && compat.Fit != nil && compat.Fit.Applied {
		character["body"] = baseBody
		compat.Fit.Applied = false
		notes = append(notes, "Pushup 调整未能载入，已重试基础体型")
		packet, notes, err = loadPreview()
	}
	if err != nil && ctx.Err() == nil && character["boneModifiers"] != nil {
		boneFallback = true
		delete(character, "boneModifiers")
		notes = append(notes, "应用 ABMX 调整时加载失败，已重试基础骨骼")
		packet, notes, err = loadPreview()
	}
	if err != nil {
		return info, err
	}
	mark("worker")
	type outfitReply struct {
		Warnings         []string
		Meshes           []accessoryMesh
		Materials        []previewEyeMaterial
		CharacterPreview struct {
			ShoeColors map[int][][]float32
			SculptPose json.RawMessage
			BoneRoots  []modelBoneRoot
			Motion     struct {
				Catalog      []struct{ ID string }
				BindingTable [][2]uint32
				Body         struct{ Nodes []modelRigNode }
			}
			Parts []struct {
				Role, Name, Asset string
				Index             int
			}
		}
	}
	var reply outfitReply
	if err = json.Unmarshal(modelMetadata(packet), &reply); err != nil {
		m.session.reject(packet)
		return info, err
	}
	// Two installed mods can carry the same virtual bundle with different
	// renderer splits. Validate one alternative against the actual card.
	if alt, targets := previewSplitCandidate(character, reply.Meshes, materials.edits); alt != nil {
		var next outfitReply
		var slots map[string]previewMaterialSlot
		data, _, e := a.loadModelPacket(ctx, root, alt, slices.Clone(notes), mark, &slots, previewModReport{}, game != sourceGame)
		if e == nil && json.Unmarshal(data, &next) == nil && len(next.Warnings) <= len(reply.Warnings) &&
			previewSplitMatches(next.Meshes, targets) {
			character, packet, reply, selectedSlots = alt, data, next, slots
			notes = append(notes, fmt.Sprintf("已按卡内分件记录匹配同路径资源 · %d 个饰品槽", len(targets)))
		}
	}
	roles := map[string]bool{}
	for _, p := range reply.CharacterPreview.Parts {
		roles[p.Role] = true
	}
	hiddenHead := !roles["head"] && previewHidesHead(character["pieces"].([]modelFields))
	if hiddenHead {
		notes = append(notes, "已识别 No Head 替换，原版头部由卡片主动隐藏。")
	}
	if (!roles["head"] && !hiddenHead) || !roles["body"] {
		m.session.reject(packet)
		if !roles["head"] && !hiddenHead {
			for _, part := range character["pieces"].([]modelFields) {
				if guid, ok := part["guid"].(string); part["role"] == "head" && ok && guid != "" {
					return info, fmt.Errorf("没有载入头模 %s（槽位 %v）。请在 Mod 仓库中核对该 GUID、版本和游戏目录。", guid, part["slot"])
				}
			}
		}
		msg := "无法匹配角色头部或身体资源，请检查游戏版本和所需 Mod"
		for _, s := range append(reply.Warnings, notes...) {
			if strings.Contains(s, "头部") || strings.Contains(s, "身体") || strings.Contains(s, "缺失或未索引") {
				msg += " · " + s
				break
			}
		}
		return info, errors.New(msg)
	}
	if external != nil && !roles["clothes"] && !roles["clothesPart"] {
		m.session.reject(packet)
		if len(unresolved) > 0 {
			ids := slices.Sorted(maps.Keys(unresolved))
			return info, fmt.Errorf("没有载入衣装部件。请检查 %s 的 Mod 目录或外部仓库，缺失或未索引 · %s", strings.ToUpper(game), strings.Join(ids[:min(3, len(ids))], "、"))
		}
		return info, errors.New("未能载入服装，请检查服装卡中的衣装部件及所需 Mod")
	}
	group := outfitGroup{token: card.token, shoes: shoes, bones: useBones, fit: useFit}
	if warm != nil {
		if ctx.Err() != nil {
			return info, ctx.Err()
		}
		warm.retained = m.session.tagOutfit(packet, group, outfit)
		return info, nil
	}
	if sculpt != nil {
		for slot := range sculpt.shoeColors {
			sculpt.shoeColors[slot] = reply.CharacterPreview.ShoeColors[slot]
		}
	}
	var heel *previewHeel
	for _, part := range reply.CharacterPreview.Parts {
		if part.Role == "clothes" && part.Index == 7+shoes {
			heel = a.previewShoe(ctx, root, card.game, part.Index, part.Name, part.Asset, character["pieces"].([]modelFields), selectedSlots[fmt.Sprintf("1/%d", part.Index)])
			break
		}
	}
	states := map[string]bool{}
	for _, motion := range reply.CharacterPreview.Motion.Catalog {
		states[motion.ID] = true
	}
	name := card.fullName(card.fields())
	if name == "" {
		name = filepath.Base(card.path)
	}
	bindings := a.recoverAccessoryBindings(ctx, character, reply.Meshes, reply.Warnings)
	accessoryTints, emptyPupils := modelSurfaceChoices(character)
	compat.BodyMasks = a.garmentBodyMasks(ctx, root, card.game, character, &materials)
	var eyes []previewEyeController
	if card.game == "kk" {
		if !emptyPupils["L"] || !emptyPupils["R"] || hasIrisLayer(materials) {
			eyes = a.recoverPreviewEyes(ctx, root, character, reply.Materials, reply.Meshes)
		}
		if len(eyes) > 0 {
			notes = append(notes, "已从头模核对左右眼控制器")
		}
		table := outfitOverlayTable(card, outfit, external)
		compat.Coverage = materials.outfitMasks(table)
		compat.FullBraMask = fullBraMask(materials.textures[compat.Coverage["BraMask"]].data)
		compat.Garments = materials.garmentLayers(table)
		compat.RecoveredMasks = a.recoverOutfitMasks(ctx, root, character, &materials, compat.Coverage, reply.Warnings)
		for _, part := range reply.CharacterPreview.Parts {
			if part.Role == "clothes" && part.Index == 0 {
				if materials.topBodyMask(card, outfit, external, compat.Coverage) {
					notes = append(notes, "PPCAM · 已应用上衣身体遮罩")
				}
				break
			}
		}
	}
	// DBDE can be installed without the simpler editor. Resolve the same
	// component IDs in both cases before handing the data to either renderer.
	rootRequests := append([]modelAccessoryEdit(nil), compat.AccessoryPhysics...)
	for _, edit := range compat.Dynamics {
		if edit.Slot >= 0 && card.game == "kk" {
			rootRequests = append(rootRequests, modelAccessoryEdit{Slot: edit.Slot, Name: filepath.Base(edit.Path)})
		}
	}
	compat.BoneRoots = reply.CharacterPreview.BoneRoots
	if len(rootRequests) > 0 && len(compat.BoneRoots) == 0 && card.game == "kk" {
		compat.BoneRoots = a.accessoryRoots(ctx, character, rootRequests)
	}
	if len(bindings) > 0 {
		notes = append(notes, fmt.Sprintf("饰品服装 · 已从原资源提取 %d 组身体骨骼绑定", len(bindings)))
	}
	var makerImage []byte
	var makerState []makerSurface
	if card.game == "kk" && outfit == 0 && effects == nil {
		makerImage, makerState = readMakerReference(unityExecutableDir(), card.token)
	}
	var kkltVersion string
	if game == "kk" {
		_, kkltVersion = a.previewShaderPackages(ctx, game, root).selectKKLT(m.kklt.versionOf)
	}
	m.Lock()
	defer m.Unlock()
	if m.pending != id || ctx.Err() != nil {
		return info, context.Canceled
	}
	mark("verify")
	m.wardrobe = nil
	if external == nil && count > 1 && sculpt == nil {
		m.session.tagOutfit(packet, group, outfit)
		m.wardrobe = &outfitPlan{group: group, stages: make([]int, count)}
	}
	m.library.clear()
	m.motionBindings = make([]uint32, 0, len(reply.CharacterPreview.Motion.BindingTable))
	for _, entry := range reply.CharacterPreview.Motion.BindingTable {
		m.motionBindings = append(m.motionBindings, entry[0])
	}
	m.id, m.pending, m.portrait = id, "", nil
	m.root, m.packet, m.states = root, packet, states
	m.sourcePath, m.sourceToken, m.outfit = card.path, card.token, outfit
	m.sculpt = sculpt
	m.sculptPose = reply.CharacterPreview.SculptPose
	if effects != nil {
		m.sourceToken = ""
	}
	m.emblemBundle = emblemBundle
	m.materials = materials
	m.objGeometry = geometry
	if len(card.face) > 0 && len(card.face) <= editorMaxImageBytes {
		if n, err := editorPNGSize(card.face); err == nil {
			m.portrait = append([]byte(nil), card.face[:n]...)
		}
	}
	a.logs.add("角色预览", "%s · %s · %d 个动作", strings.ToUpper(card.game), filepath.Base(card.path), len(states))
	info = ModelInfo{ID: id, Game: card.game, Title: name, Outfits: count, HairColors: colors, HairTints: tints, Notes: notes, Emblem: emblem, HasPortrait: len(m.portrait) > 0, EyesOpen: 1, Blink: true}
	if game != sourceGame {
		info.SourceGame = sourceGame
		info.StockHead = selectedSlots["4/0"].Missing
		info.Notes = append([]string{fmt.Sprintf("%s 角色卡使用 %s 资源兼容预览。原卡保持不变，缺少的 Mod 可能影响外观。", strings.ToUpper(sourceGame), strings.ToUpper(game))}, info.Notes...)
	}
	info.Heel = heel
	info.Sculpt = sculptData
	info.HiddenHead = hiddenHead
	info.AccessoryBindings = bindings
	m.maker, info.Maker = makerImage, makerState
	info.AccessoryTints, info.EmptyPupils = accessoryTints, emptyPupils
	info.HasMaterialEdits = len(materials.edits) > 0
	info.Overlays = materials.overlays
	info.ObjImport = objInfo
	info.Selector = selector
	info.Graphics = graphics
	info.Plugins, info.HairAccessories = plugins, hairAccessories
	compat.resolveParents(reply.CharacterPreview.Motion.Body.Nodes)
	info.Compatibility = compat
	info.RecoveredEyes = eyes
	info.BoneCount, info.BoneFallback = boneCount, boneFallback
	info.Outfit, info.SavedOutfit, info.Shoes, info.HasShoeChoice = outfit, saved, shoes, hasShoes
	info.MaterialSlots = selectedSlots
	info.ClothingUnlocked = previewClothingUnlocked(card, outfit, effects)
	info.UnresolvedMods = unresolved
	info.LocalTextures = local.report
	info.KKLTVersion = kkltVersion
	info.OutfitNames = modelOutfitNames(source, count)
	if effects != nil {
		if sculpt != nil && sculpt.trial != nil {
			coordinatePath = sculpt.trial.path
			info.EditableTrial = true
		}
		info.TrialName = strings.TrimSuffix(filepath.Base(coordinatePath), filepath.Ext(coordinatePath))
		kept := map[int]bool{}
		for _, slot := range effects.slots {
			kept[slot] = true
		}
		for _, piece := range character["pieces"].([]modelFields) {
			if piece["role"] != "accessory" {
				continue
			}
			slot := piece["index"].(int)
			if kept[slot] {
				info.TrialHair = append(info.TrialHair, slot)
			} else if headAttachment(piece) || piece["hairToAccessory"] == true {
				info.TrialHeadwear = append(info.TrialHeadwear, slot)
			}
		}
	}
	if status := card.block("Status"); status != nil && status.data != nil {
		if n, ok := modelNumber(status.data.at("hohoAkaRate")); ok && n >= 0 && n <= 1 {
			info.BlushRate = n
		}
		info.EyesLook, _ = status.data.at("eyesLookPtn").integer()
		if eyes := status.data.at("eyesOpenMax"); eyes != nil {
			if f, ok := editorSnapshot(eyes, 0).(float64); ok && f >= 0 && f <= 1 {
				info.EyesOpen = f
			} else if n, ok := eyes.integer(); ok && (n == 0 || n == 1) {
				info.EyesOpen = float64(n)
			}
		}
		if blink := status.data.at("eyesBlink"); blink != nil {
			info.Blink = blink.truth()
		}
		info.HideEyeHighlight = status.data.at("hideEyesHighlight").truth()
	}
	// A trial can only be saved through the version-checked composite draft.
	m.unityInfo, m.unityToken, m.unityTop = info, card.token, nil
	if info.Game == "kks" {
		for _, part := range character["pieces"].([]modelFields) {
			if part["role"] == "clothes" && part["index"] == 0 && part["categoryNo"] == 105 && part["slot"].(int) > 2 {
				m.unityTop = modelFields{"slot": part["slot"], "colors": modelClothesColors(105, part["fields"].(modelFields))}
			}
		}
	}
	return info, nil
}

func (a *App) ModelMotion(id, state string) (string, error) {
	m := &a.model
	m.Lock()
	if id != "" && m.id == id {
		if ref, ok := m.library.refs[state]; ok {
			return a.loadExternalMotionLocked(id, ref)
		}
	}
	if m.id != id || !m.states[state] {
		m.Unlock()
		return "", errors.New("请从当前角色的动作列表选择")
	}
	if m.cancel != nil {
		m.cancel()
	}
	ctx, cancel := context.WithCancel(context.Background())
	m.cancel = cancel
	root := m.root
	m.Unlock()
	defer cancel()
	packet, err := runModelWorker(ctx, a.modelRuntimeDir(), modelFields{"mode": "standing-motion", "root": root, "state": state}, 16<<20)
	return string(packet), err
}

// The embedded viewer needs only PNG dimensions to bind its materials.
// Leave the full packet intact for conversion, WebGL, editing and export.
var packetImagePrefix = []byte(`"image":"iVBORw0KGgo`)

func unityHeaderPacket(packet []byte) []byte {
	var out []byte
	start, scan := 0, 0
	for {
		match := bytes.Index(packet[scan:], packetImagePrefix)
		if match < 0 {
			break
		}
		pos := scan + match + len(`"image":"`)
		n := bytes.IndexByte(packet[pos:], '"')
		if n < 0 {
			return packet
		}
		scan = pos + n
		if n <= 4096 || n%4 != 0 || bytes.IndexByte(packet[pos:scan], '\\') >= 0 {
			continue
		}
		out = append(out, packet[start:pos+32]...)
		out = append(out, `","packetOffset":`...)
		out = strconv.AppendInt(out, int64(pos), 10)
		start = scan + 1
	}
	if start == 0 {
		return packet
	}
	return append(out, packet[start:]...)
}

func packetTexture(packet []byte, offset int) []byte {
	start := offset - len(`"image":"`)
	if start < 0 || start >= len(packet) || !bytes.HasPrefix(packet[start:], packetImagePrefix) {
		return nil
	}
	end := bytes.IndexByte(packet[offset:], '"')
	if end < 32 || end%4 != 0 {
		return nil
	}
	buf := make([]byte, base64.StdEncoding.DecodedLen(end))
	n, err := base64.StdEncoding.Decode(buf, packet[offset:offset+end])
	if err != nil {
		return nil
	}
	return buf[:n]
}

func (a *App) modelData(w http.ResponseWriter, r *http.Request) {
	if studio := a.cover.Load(); studio != nil && studio.id == r.URL.Query().Get("id") {
		studio.app.modelData(w, r)
		return
	}
	m := &a.model
	m.Lock()
	var packet []byte
	var bundle, root string
	var gradeGame string
	mime := "application/json"
	if m.id != "" && m.id == r.URL.Query().Get("id") {
		switch r.URL.Query().Get("asset") {
		case "":
			packet = m.packet
		case "packetTexture":
			packet, mime = m.packet, "image/png"
		case "portrait":
			packet, mime = m.portrait, "image/png"
		case "maker":
			packet, mime = m.maker, "image/png"
		case "grade":
			gradeGame, root = m.unityInfo.Game, m.root
		case "filters":
			root, gradeGame = m.root, m.unityInfo.Game
			m.Unlock()
			a.modelFilters(w, r, root, gradeGame)
			return
		case "background":
			root = m.root
			m.Unlock()
			modelBackground(w, r, root)
			return
		case "emblem":
			bundle, root = m.emblemBundle, m.root
		case "edits":
			packet = m.materials.edits
		case "obj":
			packet, mime = m.objGeometry, "application/octet-stream"
		case "texture":
			t := m.materials.textures[r.URL.Query().Get("texture")]
			packet, mime = t.data, t.mime
			if r.URL.Query().Has("header") {
				packet, mime = packet[:min(len(packet), 65536)], "application/octet-stream"
			}
		}
	}
	m.Unlock()
	switch r.URL.Query().Get("asset") {
	case "packetTexture":
		offset, _ := strconv.Atoi(r.URL.Query().Get("offset"))
		packet = packetTexture(packet, offset)
	case "":
		if r.URL.Query().Get("headers") == "1" {
			packet = unityHeaderPacket(packet)
		}
	}
	if gradeGame != "" {
		packet, mime = modelGrade(root, gradeGame), "application/octet-stream"
		if len(packet) == 0 {
			w.WriteHeader(http.StatusNoContent)
			return
		}
	}
	w.Header().Set("Cache-Control", "no-store")
	if bundle != "" {
		file, err := os.OpenInRoot(root, filepath.Join("abdata", "chara", bundle))
		if err != nil {
			http.NotFound(w, r)
			return
		}
		defer file.Close()
		stat, err := file.Stat()
		if err != nil || !stat.Mode().IsRegular() || stat.Size() > 24<<20 {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "application/octet-stream")
		_, _ = io.CopyN(w, file, stat.Size())
		return
	}
	if len(packet) == 0 {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Content-Type", mime)
	_, _ = w.Write(packet)
}
