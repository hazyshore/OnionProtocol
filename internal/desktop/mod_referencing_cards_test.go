package desktop

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestModReferencingCardsUsesBothCardCheckCaches(t *testing.T) {
	r, _, _, cardsDir := modFixture(t)
	db, err := r.connection()
	if err != nil {
		t.Fatal(err)
	}
	cardPath := func(name string) string {
		path := filepath.Join(cardsDir, name)
		if err := os.WriteFile(path, []byte("card"), 0o600); err != nil {
			t.Fatal(err)
		}
		return path
	}
	// 索引里有一条带迁移旧名的 Mod（迁移名须纳入匹配）。
	if _, err = db.Exec(`INSERT INTO zipmod_global_index(source_key,guid,primary_guid,migration_guids,payload,updated_at) VALUES(?,?,?,?,?,1)`,
		"kk_mods", "com.example.sakura", "com.example.sakura", `["com.example.old"]`, "{}"); err != nil {
		t.Fatal(err)
	}
	insertCardCache := func(path, kind, reqJSON string) {
		t.Helper()
		if _, err := db.Exec(`INSERT INTO mod_check_card_cache(path_key,path,file_size,mtime_ns,file_type,parser_version,requirements_json,shaders_json,updated_at)
			VALUES(?,?,?,?,?,?,?,?,1)`,
			normalizedModKey(path), path, 1, 1, kind, completionCacheVersion(kind), reqJSON, "[]"); err != nil {
			t.Fatal(err)
		}
	}
	insertCardCache(cardPath("CardA.png"), "character", `[{"guid":"com.example.sakura","category":"12"}]`)
	insertCardCache(cardPath("CardB.png"), "coordinate", `[{"guid":"com.example.OLD","category":"12"}]`)
	insertCardCache(cardPath("CardC.png"), "character", `[{"guid":"com.other.mod","category":"12"}]`)
	insertV3Card := func(path string, guids string) {
		t.Helper()
		if _, err := db.Exec(`INSERT INTO zipmod_v3_card_dependencies(path_key,file_size,mtime_ns,parser_version,guids) VALUES(?,?,?,?,?)`,
			normalizedModKey(path), 1, 1, modCardParserVersion, guids); err != nil {
			t.Fatal(err)
		}
	}
	insertV3Card(cardPath("CardD.png"), `["com.example.sakura"]`)
	insertV3Card(cardPath("CardA.png"), `["com.example.sakura"]`) // 与补全缓存同一张 → 去重
	insertV3Card(cardPath("CardE.png"), `["com.other.mod"]`)
	cards, err := modReferencingCards(context.Background(), db, "com.example.sakura")
	if err != nil {
		t.Fatal(err)
	}
	if len(cards) != 3 {
		t.Fatalf("referencing cards = %+v", cards)
	}
	byName := map[string]ModReferencingCard{}
	for _, card := range cards {
		byName[card.Name] = card
	}
	if card := byName["CardA.png"]; card.Path != cardPath("CardA.png") || card.Kind != "character" {
		t.Fatalf("CardA = %+v", card)
	}
	if card := byName["CardB.png"]; card.Kind != "coordinate" {
		t.Fatalf("migration alias card = %+v", card)
	}
	if card, ok := byName["CardD.png"]; !ok || card.Kind != "" || !strings.EqualFold(card.Path, cardPath("CardD.png")) {
		t.Fatalf("v3 cache card = %+v", card)
	}
	if _, ok := byName["CardC.png"]; ok {
		t.Fatal("unrelated card leaked")
	}
	empty, err := modReferencingCards(context.Background(), db, "com.example.nobody")
	if err != nil || len(empty) != 0 {
		t.Fatalf("unknown guid = %+v %v", empty, err)
	}
}
