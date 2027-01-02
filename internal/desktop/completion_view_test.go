package desktop

import (
	"fmt"
	"slices"
	"testing"
)

func TestCompletionViewPagingAndScope(t *testing.T) {
	app := &App{}
	report := &app.completion.report
	report.ID = "large"
	for card := range 1100 {
		path := fmt.Sprintf("D:\\Cards\\%04d.png", card)
		for slot := range 3 {
			r := CompletionRow{ID: fmt.Sprint(len(report.Rows) + 1), Game: "kk", CardPath: path, Card: fmt.Sprintf("%04d.png", card),
				GUID: "shared", Slot: fmt.Sprint(slot), Local: "not_found", Cloud: "unchecked"}
			if slot == 1 {
				r.Local = "installed"
			}
			if slot == 2 {
				r.GUID = fmt.Sprintf("mod%d", card)
				r.Cloud = "available"
				r.Candidates = []CompletionCandidate{{ID: "a"}}
			}
			report.Rows = append(report.Rows, r)
		}
	}
	first := report.publish()
	info, err := app.CompletionReportOverview(report.ID, first.Revision, 0)
	if err != nil || info.Next != completionBatchSize*3 || len(info.Counts) != completionBatchSize || info.Counts[report.Rows[0].CardPath] != 2 {
		t.Fatalf("overview %d %d %v", info.Next, len(info.Counts), err)
	}
	rest, err := app.CompletionReportOverview(report.ID, first.Revision, info.Next)
	if err != nil || rest.Next != 0 || len(rest.Counts) != 1100-completionBatchSize {
		t.Fatalf("overview tail: %v", err)
	}
	q := CompletionViewQuery{Filter: "missing", Group: true}
	view := func(page int, selected bool, c CompletionViewChange) CompletionViewPage {
		t.Helper()
		v, err := app.CompletionReportView(report.ID, report.Revision, q, page, selected, c)
		if err != nil {
			t.Fatal(err)
		}
		return v
	}
	noChange := CompletionViewChange{}
	v := view(0, false, noChange)
	if v.Matches != 2200 || v.Groups != 1101 || len(v.Items) != 50 || v.Items[0].Cards != 1100 || len(v.Items[0].Sample) != 5 || v.Counts["all"] != 3300 || v.Scope["download"] != 1100 {
		t.Fatalf("unexpected first page: groups %d, matches %d, counts %v", v.Groups, v.Matches, v.Counts)
	}
	page2 := view(1, true, noChange)
	v = view(1, true, CompletionViewChange{First: v.Items[0].Row.ID, Last: page2.Items[0].Row.ID, Checked: true})
	if v.Selected != 1150 || v.Scope["download"] != 50 || v.Items[0].Checked != 1 {
		t.Fatalf("selection = %d, %+v", v.Selected, v.Scope)
	}
	page, err := app.CompletionActionPage(report.ID, report.Revision, "query", "", true, "", 0)
	if err != nil || len(page.Rows) != completionBatchSize || page.Next == 0 {
		t.Fatalf("action page: %d %v", len(page.Rows), err)
	}
	tail, err := app.CompletionActionPage(report.ID, report.Revision, "query", "", true, "", page.Next)
	if err != nil || len(tail.Rows) != 1150-completionBatchSize || tail.Next != 0 {
		t.Fatalf("action tail: %d %v", len(tail.Rows), err)
	}
	q.Filter = "cloud_available"
	q.Search = "MOD1099"
	v = view(22, true, noChange)
	if len(v.Items) != 1 || v.Page != 0 || v.Items[0].Row.ID != "3300" || v.Selected != 1150 {
		t.Fatalf("last record: %+v", v)
	}
	download, err := app.CompletionActionPage(report.ID, report.Revision, "download", "", true, "3300", 0)
	if err != nil || len(download.Rows) != 1 || download.Rows[0].ID != "3300" || len(download.Rows[0].Candidates) != 1 {
		t.Fatalf("specific download: %+v %v", download, err)
	}
	q = CompletionViewQuery{Filter: "all", Card: "d:\\cards\\1099.png"}
	v = view(0, false, noChange)
	if v.Groups != 3 || v.Scope["missing"] != 2 {
		t.Fatalf("card scope: %+v", v)
	}
	card, err := app.CompletionActionPage(report.ID, report.Revision, "query", q.Card, false, "", 0)
	if err != nil || len(card.Rows) != 2 || card.Rows[1].ID != "3300" {
		t.Fatalf("card: %+v %v", card, err)
	}
	report.Rows[0].Local = "installed"
	report.publish()
	if _, err := app.CompletionReportView(report.ID, first.Revision, q, 0, false, noChange); err == nil {
		t.Fatal("accepted stale report")
	}
	q = CompletionViewQuery{Filter: "missing", Group: true}
	v = view(0, true, noChange)
	if v.Matches != 2199 || v.Selected != 1150 || v.Items[0].Row.ID != "3" {
		t.Fatal("stale grouping after report update")
	}
}

func TestCompletionViewGroupingAndFilters(t *testing.T) {
	app := &App{}
	report := &app.completion.report
	report.ID = "test"
	for i := range 5 {
		r := CompletionRow{ID: fmt.Sprint(i), CardPath: fmt.Sprint(i), GUID: "same", Local: "not_found", Cloud: "available", Candidates: []CompletionCandidate{{ID: "shared"}}}
		switch i {
		case 0:
			r.CloudPending = true
		case 1:
			r.Candidates[0].ID = "other"
		case 2:
			r.Local = "guid_only"
			r.candidate = &shareCatalogMod{ModRow: ModRow{Path: "test.zipmod"}}
			r.ModPath = "test.zipmod"
		}
		report.Rows = append(report.Rows, r)
	}
	report.publish()
	for filter, want := range map[string]int{"all": 4, "available": 1, "review": 1, "cloud_checked": 3, "cloud_pending": 1, "not_found": 3, "installed": 0} {
		v, err := app.CompletionReportView("test", report.Revision, CompletionViewQuery{Group: true, Filter: filter, Sort: "card", Desc: true}, 0, false, CompletionViewChange{})
		if err != nil || v.Groups != want {
			t.Fatalf("%s: %d groups, %v", filter, v.Groups, err)
		}
	}
	for action, want := range map[string][]string{"copy": {"2"}, "retry": {"0"}, "download": {"0", "1", "2", "3", "4"}} {
		p, err := app.CompletionActionPage("test", report.Revision, action, "", false, "", 0)
		var got []string
		for _, r := range p.Rows {
			got = append(got, r.ID)
		}
		if err != nil || !slices.Equal(got, want) {
			t.Fatalf("%s: %v %v", action, got, err)
		}
	}
}

func TestCompletionRowCards(t *testing.T) {
	app := &App{}
	report := &app.completion.report
	report.ID = "cards"
	for i := range 4 {
		report.Rows = append(report.Rows, CompletionRow{ID: fmt.Sprint(i + 1), Game: "kk",
			CardPath: fmt.Sprintf("D:\\Cards\\%d.png", i/2), Card: fmt.Sprintf("%d.png", i/2),
			GUID: "same", Local: "not_found", Cloud: "unchecked"})
	}
	report.publish()
	v, err := app.CompletionReportView("cards", report.Revision, CompletionViewQuery{Filter: "missing", Group: true}, 0, false, CompletionViewChange{})
	if err != nil || len(v.Items) != 1 || v.Items[0].Cards != 2 || len(v.Items[0].Thumbs) != 2 {
		t.Fatalf("group thumbs: %+v %v", v.Items, err)
	}
	if v.Items[0].Thumbs[0] != "D:\\Cards\\0.png" || v.Items[0].Thumbs[1] != "D:\\Cards\\1.png" {
		t.Fatalf("thumbs: %v", v.Items[0].Thumbs)
	}
	page, err := app.CompletionRowCards("cards", report.Revision, v.Items[0].Row.ID, 0)
	if err != nil || page.Total != 2 || len(page.Cards) != 2 || page.Next != 0 {
		t.Fatalf("row cards: %+v %v", page, err)
	}
	if page.Cards[0].Name != "0.png" || page.Cards[1].Path != "D:\\Cards\\1.png" {
		t.Fatalf("cards: %+v", page.Cards)
	}
	one, err := app.CompletionRowCards("cards", report.Revision, v.Items[0].Row.ID, 1)
	if err != nil || one.Total != 2 || len(one.Cards) != 1 || one.Cards[0].Name != "1.png" || one.Next != 0 {
		t.Fatalf("offset cards: %+v %v", one, err)
	}
	if _, err := app.CompletionReportView("cards", report.Revision, CompletionViewQuery{Filter: "missing"}, 0, false, CompletionViewChange{}); err != nil {
		t.Fatal(err)
	}
	single, err := app.CompletionRowCards("cards", report.Revision, "3", 0)
	if err != nil || single.Total != 1 || len(single.Cards) != 1 || single.Cards[0].Name != "1.png" {
		t.Fatalf("single row cards: %+v %v", single, err)
	}
	if _, err := app.CompletionRowCards("cards", report.Revision, "999", 0); err == nil {
		t.Fatal("accepted unknown row")
	}
}

func TestCompletionRowCardsPaging(t *testing.T) {
	app := &App{}
	report := &app.completion.report
	report.ID = "paging"
	for i := range 2*completionCardPageSize + 1 {
		name := fmt.Sprintf("Card%03d.png", i)
		for range 2 {
			report.Rows = append(report.Rows, CompletionRow{ID: fmt.Sprint(len(report.Rows)), Card: name,
				CardPath: "D:/Cards/" + name, GUID: "shared", Local: "not_found"})
		}
	}
	report.publish()
	query := CompletionViewQuery{Filter: "missing", Group: true}
	view := func() CompletionViewPage {
		t.Helper()
		v, err := app.CompletionReportView(report.ID, report.Revision, query, 0, false, CompletionViewChange{})
		if err != nil || len(v.Items) != 1 {
			t.Fatalf("view: %+v %v", v, err)
		}
		return v
	}
	rowID := view().Items[0].Row.ID
	for _, offset := range []int{0, 60, 120, 121, 60} {
		page, err := app.CompletionRowCards(report.ID, report.Revision, rowID, offset)
		want := min(60, 121-offset)
		if err != nil || page.Total != 121 || len(page.Cards) != want ||
			(offset < 120 && page.Next != offset+60) || (offset >= 120 && page.Next != 0) {
			t.Fatalf("offset %d: %+v %v", offset, page, err)
		}
		for i, card := range page.Cards {
			if card.Name != fmt.Sprintf("Card%03d.png", offset+i) {
				t.Fatalf("wrong card at %d: %+v", offset+i, card)
			}
		}
	}
	if v := view(); v.Items[0].Members != len(report.Rows) || v.Items[0].Cards != 121 {
		t.Fatal("card paging changed the original group")
	}
	query.Search = "Card000"
	view()
	page, err := app.CompletionRowCards(report.ID, report.Revision, rowID, 0)
	if err != nil || page.Total != 1 || page.Next != 0 {
		t.Fatalf("stale cards after filtering: %+v %v", page, err)
	}
	report.publish()
	if _, err := app.CompletionRowCards(report.ID, report.Revision-1, rowID, 0); err == nil {
		t.Fatal("accepted stale report revision")
	}
}

func BenchmarkCompletionRowCards(b *testing.B) {
	const cardCount = 50000
	const pages = (cardCount + completionCardPageSize - 1) / completionCardPageSize
	app := &App{}
	report := &app.completion.report
	report.ID = "review"
	for i := range cardCount {
		report.Rows = append(report.Rows, CompletionRow{ID: fmt.Sprint(i), Game: "kk",
			CardPath: fmt.Sprintf("D:/Cards/Collection/A/Person%d.png", i), Card: fmt.Sprintf("Person%d.png", i),
			GUID: "shared", Local: "not_found", Cloud: "unchecked"})
	}
	report.publish()
	_, err := app.CompletionReportView(report.ID, report.Revision, CompletionViewQuery{Group: true, Filter: "missing"}, 0, false, CompletionViewChange{})
	if err != nil {
		b.Fatal(err)
	}
	b.ReportAllocs()
	b.ResetTimer()
	for i := range b.N {
		offset := (i % pages) * completionCardPageSize
		page, err := app.CompletionRowCards(report.ID, report.Revision, "0", offset)
		if err != nil || page.Total != cardCount || len(page.Cards) != min(completionCardPageSize, cardCount-offset) {
			b.Fatal("incorrect page", err)
		}
	}
}
