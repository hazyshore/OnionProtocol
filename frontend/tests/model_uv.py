"""Check preview registration and PNG layers using asymmetric UVs and a non-square texture."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


class MaterialAssets(Assets):
    extensions_map = {**Assets.extensions_map, ".js": "text/javascript"}


def check(browser, url):
    page = browser.new_page(viewport={"width": 1080, "height": 700}, device_scale_factor=1.5)
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url, wait_until="networkidle")
    page.evaluate("""async()=>{
      const {textureDialog}=await import("/model-material-dialogs.js");
      const c=document.createElement("canvas"),ctx=c.getContext("2d");
      c.width=1024;c.height=512;
      ctx.fillStyle="#8a9baa";ctx.fillRect(0,0,1024,512);
      ctx.fillStyle="#c0d5f0";ctx.fillRect(0,0,1024,128);
      const file=await new Promise(resolve=>c.toBlob(resolve));
      const uv={count:3,getX:i=>[.25,.75,.5][i],getY:i=>[.75,.75,.5][i]};
      const mesh={geometry:{attributes:{uv}}};
      window.saved=[];
      window.openUV=(empty=false,linked=false)=>textureDialog(document.querySelector("#sort"),"主贴图",()=>file,{
        bindings:empty?[]:[{mesh,index:0}],transform:[1,1,0,0],
        locate:linked?(point=>window.marker=point):null,
        async save(blob){
          const img=await createImageBitmap(blob);
          c.width=img.width;c.height=img.height;
          ctx.drawImage(img,0,0);
          const at=(x,y)=>Array.from(ctx.getImageData(x*c.width,y*c.height,1,1).data);
          saved.push({w:c.width,h:c.height,top:at(.1,.1),line:at(.5,.25),bottom:at(.5,.75)});
          img.close();
          return true;
        }
      });
      window.hitUV=()=>document.querySelector(".me-image").uvPicker({mesh,index:0,uv:[.5,.625]});
      openUV();
    }""")
    loc = page.locator
    expect(loc(".me-image-tools small")).to_have_text("1024 × 512")
    expect(loc(".me-uv-overlay")).to_be_hidden()
    loc('[aria-label="显示 UV"]').click()
    expect(loc(".me-uv-overlay")).to_be_visible()

    def aligned():
        page.wait_for_function("""()=>{
          const canvas=document.querySelector(".me-uv-overlay");
          const a=canvas.getBoundingClientRect(),b=document.querySelector(".me-image-stage img").getBoundingClientRect();
          const x=(b.x+b.width*.5-a.x)*canvas.width/a.width,y=(b.y+b.height*.25-a.y)*canvas.height/a.height;
          return canvas.getContext('2d').getImageData(x-1,y-1,3,3).data.some((n,i)=>i%4===3&&n>0);
        }""")

    aligned()
    loc('.me-image [aria-label="原始尺寸"]').click()
    aligned()
    loc(".me-image-stage").hover()
    page.mouse.down()
    page.mouse.move(341, 288, steps=5)
    page.mouse.up()
    aligned()
    loc('[aria-label="显示贴图"]').uncheck()
    expect(loc(".me-image-stage img")).to_be_hidden()
    loc('[aria-label="UV 线条颜色"]').fill("#ff0000")
    loc('[aria-label="UV 透明度"]').fill("100")
    loc('[aria-label="导出 UV"]').click()
    loc('[aria-label="保存 PNG"]').click()
    page.wait_for_function("()=>saved.length===1")
    loc('[aria-label="导出内容"]').select_option("both")
    loc('[aria-label="导出分辨率"]').select_option("4096")
    loc('[aria-label="保存 PNG"]').click()
    page.wait_for_function("()=>saved.length===2")
    line, both = page.evaluate("saved")
    assert (line["w"], line["h"]) == (1024, 512)
    assert line["top"][3] == line["bottom"][3] == 0
    assert line["line"][:3] == [255, 0, 0] and line["line"][3] > 0
    assert (both["w"], both["h"]) == (4096, 2048)
    assert both["top"] == [192, 213, 240, 255] and both["bottom"] == [138, 155, 170, 255]
    assert both["line"][0] > both["line"][1]
    page.set_viewport_size({"width": 700, "height": 540})
    expect(loc(".me-uv-export button")).to_be_in_viewport()
    loc('[aria-label="显示 UV"]').click()
    expect(loc(".me-image-stage img")).to_be_visible()
    page.keyboard.press("Escape")
    expect(loc(".me-image")).to_have_count(0)
    page.evaluate("openUV(true)")
    loc('[aria-label="导出 UV"]').click()
    expect(loc(".me-uv-notice")).to_contain_text("没有可显示")
    expect(loc(".me-uv-export")).to_be_hidden()
    page.keyboard.press("Escape")
    expect(loc(".me-image")).to_have_count(0)
    page.evaluate("openUV(false,true)")
    loc('[aria-label="显示 UV"]').click()
    page.evaluate("hitUV()")
    expect(loc(".me-uv-link output")).to_contain_text("X 512")
    expect(loc(".me-uv-link output")).to_contain_text("Y 192")
    expect(loc(".me-uv-pin")).to_be_visible()
    loc('[aria-label="原始尺寸"]').click()
    loc('[aria-label="清除定位"]').click()
    expect(loc(".me-uv-pin")).to_be_hidden()
    assert page.evaluate("marker") is None
    stage = loc(".me-image-stage")
    # Zoom enables panning but must not replace the picking cursor.
    assert "model-aim.svg" in stage.evaluate("el=>getComputedStyle(el).cursor")
    box = loc(".me-image-stage img").bounding_box()
    x, y = box["x"] + box["width"] * .5, box["y"] + box["height"] * .375
    page.mouse.click(x, y)
    expect(loc(".me-uv-pin")).to_be_visible()
    u, v = page.evaluate("marker")
    assert abs(u-.5) < .002 and abs(v-.625) < .002
    page.mouse.down()
    assert "model-aim.svg" in stage.evaluate("el=>getComputedStyle(el).cursor")
    page.mouse.move(x-25, y+24, steps=4)
    assert "model-drag.svg" in stage.evaluate("el=>getComputedStyle(el).cursor")
    page.mouse.up()
    assert "model-aim.svg" in stage.evaluate("el=>getComputedStyle(el).cursor")
    assert page.evaluate("marker") == [u, v]
    loc('[aria-label="导出 UV"]').click()
    expect(loc(".me-uv-export button")).to_be_in_viewport()
    loc('[aria-label="保存 PNG"]').click()
    page.wait_for_function("()=>saved.length===3")
    assert page.evaluate("saved[2].top[3]") == 0
    page.keyboard.press("Escape")
    expect(loc(".me-image")).to_have_count(0)
    assert page.evaluate("marker") is None
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), MaterialAssets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Material UV checks passed")
        finally:
            browser.close()
            server.shutdown()
