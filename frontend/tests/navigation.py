"""Sample both directions of the main rail transition, including interrupted opens."""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from shortcuts import Assets


def check(browser, url):
    page = browser.new_page(viewport={"width": 1380, "height": 880}, device_scale_factor=1.5)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url, wait_until="networkidle")
    page.locator('[data-module="settings"]').click()
    toggle = page.locator("#navigation-toggle")
    page.wait_for_function("()=>!document.getElementById('module-navigation').getAnimations().length")
    for width, height in [(1380, 880), (1100, 510), (700, 650)]:
        page.set_viewport_size({"width": width, "height": height})
        expect(toggle).to_have_attribute("aria-expanded", str(width > 1020).lower())
        result = page.evaluate("""async()=>{
          const shell=document.querySelector('.app-shell'), bar=document.querySelector('.app-sidebar');
          const toggle=document.querySelector('#navigation-toggle'), nav=document.querySelector('#module-navigation');
          const product=document.querySelector('.product'), active=nav.querySelector('[aria-current]');
          const links=[toggle,...nav.children];
          const frame=()=>new Promise(resolve=>requestAnimationFrame(resolve));
          const transitions=()=>[...shell.getAnimations(), ...product.getAnimations()].filter(
            a=>['width','grid-template-columns'].includes(a.transitionProperty));
          await frame();
          transitions().forEach(a=>a.finish());
          await frame();
          const initial=active.offsetTop, overflow=bar.scrollHeight-bar.clientHeight;
          const failures=[];
          for(let round=0;round<2;round++){
            toggle.click();
            const animations=transitions();
            if(!animations.length)failures.push('missing width transition');
            for(const t of [0,16,32,60,90,130,170,240]){
              for(const a of animations){a.pause();a.currentTime=t}
              if(bar.scrollHeight-bar.clientHeight!==overflow || active.offsetTop!==initial)
                failures.push([round,t,'vertical jump',bar.scrollHeight,active.offsetTop]);
              for(const link of links){
                const icon=link.querySelector('.module-icon'), name=link.querySelector('.module-name');
                if(link.offsetHeight!==37 || icon.offsetLeft+icon.offsetWidth>link.clientWidth)
                  failures.push([round,t,'icon/height',link.textContent]);
                if(name.offsetWidth && getComputedStyle(name).visibility==='visible' &&
                    name.getBoundingClientRect().right>link.getBoundingClientRect().right+1)
                  failures.push([round,t,'label',link.textContent]);
              }
              if(getComputedStyle(product.lastElementChild).visibility==='visible' &&
                  product.lastElementChild.getBoundingClientRect().right>product.getBoundingClientRect().right+1)
                failures.push([round,t,'brand']);
            }
            animations.forEach(a=>a.finish());
            await frame();
          }
          return failures;
        }""")
        assert not result, (width, height, result[:4])
    page.evaluate("""async()=>{
      for(let i=0;i<5;i++){
        document.getElementById('navigation-toggle').click();
        await new Promise(resolve=>requestAnimationFrame(resolve));
      }
    }""")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(page.locator('[data-module="settings"] .module-name')).to_be_visible()
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        try:
            check(browser, f"http://127.0.0.1:{server.server_port}/")
            print("Navigation transition checks passed")
        finally:
            browser.close()
            server.shutdown()
