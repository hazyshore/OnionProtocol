package desktop

import (
	"bytes"
	"container/list"
	"io"
	"sync"

	"golang.org/x/sync/singleflight"
)

// Cache encoded PNGs only. Decoded previews can be much larger and should
// become collectible as soon as the resize finishes.
const (
	browserThumbBytes = 16 << 20
	browserThumbCount = 512
)

type browserThumbnail struct {
	id   string
	data []byte
}

type browserThumbnailCache struct {
	mu      sync.Mutex
	items   map[string]*list.Element
	recent  list.List
	bytes   int
	pending singleflight.Group
}

func (c *browserThumbnailCache) get(id string) []byte {
	c.mu.Lock()
	defer c.mu.Unlock()
	if e := c.items[id]; e != nil {
		c.recent.MoveToFront(e)
		return e.Value.(browserThumbnail).data
	}
	return nil
}

func (c *browserThumbnailCache) put(id string, data []byte) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.items == nil {
		c.items = make(map[string]*list.Element)
	}
	if c.items[id] != nil || cap(data) > browserThumbBytes {
		return
	}
	c.items[id] = c.recent.PushFront(browserThumbnail{id, data})
	c.bytes += cap(data)
	for c.bytes > browserThumbBytes || len(c.items) > browserThumbCount {
		old := c.recent.Remove(c.recent.Back()).(browserThumbnail)
		delete(c.items, old.id)
		c.bytes -= cap(old.data)
	}
}

func (c *browserThumbnailCache) load(id string, preview io.Reader) ([]byte, error) {
	value, err, _ := c.pending.Do(id, func() (any, error) {
		if data := c.get(id); data != nil {
			return data, nil
		}
		var buf bytes.Buffer
		if err := encodeThumbnail(&buf, preview); err != nil {
			return nil, err
		}
		data := bytes.Clone(buf.Bytes())
		c.put(id, data)
		return data, nil
	})
	if err != nil {
		return nil, err
	}
	return value.([]byte), nil
}
