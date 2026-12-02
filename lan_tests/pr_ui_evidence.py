"""Chromium measurements and exact-viewport screenshots for the small PR."""
import json
from pathlib import Path

from playwright.sync_api import expect


def capture_pr_ui(page, name, *, browser_version):
    evidence = Path('test_evidence/pr-nho')
    evidence.mkdir(parents=True, exist_ok=True)
    width, height = (page.viewport_size[key] for key in ('width', 'height'))
    assert (width, height) in {(1366, 768), (390, 844)}
    expect(page.locator('#workspace')).to_have_attribute('aria-busy', 'false')
    metrics = page.evaluate("""() => {
      const root = document.getElementById('workspace');
      const visible = element => element.getClientRects().length && getComputedStyle(element).visibility === 'visible';
      const rgb = value => (value.match(/[\\d.]+/g) || []).map(Number);
      const lum = ([r, g, b]) => [r, g, b].reduce((sum, byte, i) => {
        const v = byte / 255;
        return sum + [0.2126, 0.7152, 0.0722][i] * (v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4);
      }, 0);
      const contrast = (a, b) => {
        a = lum(a); b = lum(b);
        return (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
      };
      const composite = (front, back) => {
        const alpha = front[3] ?? 1;
        return back.map((value, i) => alpha * front[i] + (1-alpha) * value);
      };
      const background = element => {
        if (!element) return [255, 255, 255];
        const bg = rgb(getComputedStyle(element).backgroundColor);
        return bg[3] === 0 ? background(element.parentElement)
          : bg[3] === undefined || bg[3] === 1 ? bg : composite(bg, background(element.parentElement));
      };
      const text = [...root.querySelectorAll('*')].filter(el => visible(el)
        && [...el.childNodes].some(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim()))
        .map(el => {
          const style = getComputedStyle(el), bg = background(el), size = parseFloat(style.fontSize);
          const ratio = contrast(composite(rgb(style.color), bg), bg);
          return {caption: el.innerText.trim().slice(0, 90), size, color: style.color,
                  background: bg.map(v => Math.round(v)), contrast: Math.round(ratio * 100) / 100,
                  large: size >= 24 || (size >= 18.6 && Number(style.fontWeight) >= 700)};
        });
      const controls = [...document.querySelectorAll('#workspace :is(button,input,select,textarea,[role=tab]), #navigation button')]
        .filter(el => visible(el) && !['radio', 'checkbox'].includes(el.type))
        .map(el => {
          const style = getComputedStyle(el), box = el.getBoundingClientRect();
          const bg = background(el.parentElement);
          return {caption: el.textContent.trim().slice(0, 70) || el.name, element: el.tagName,
                  width: box.width, height: box.height, enabled: !el.disabled,
                  border: Math.round(100 * contrast(composite(rgb(style.borderTopColor), bg), bg)) / 100};
        });
      const focus = [...root.querySelectorAll('button, input, select, textarea')].find(el => visible(el) && !el.disabled);
      const scroll = [scrollX, scrollY];
      let focusStyle = null;
      if (focus) {
        focus.focus({preventScroll: true});
        const style = getComputedStyle(focus);
        focusStyle = {width: style.outlineWidth, color: style.outlineColor, style: style.outlineStyle,
                      shadow: style.boxShadow};
        focus.blur();
        scrollTo(...scroll);
      }
      return {innerWidth, innerHeight, scrollWidth: document.documentElement.scrollWidth,
              text, controls, focus: focusStyle, unresolvedTemplate: root.innerText.includes('{'+'{')};
    }""")
    assert not metrics['unresolvedTemplate']
    metrics['browser'] = browser_version
    stem = f'pr-nho-{name}-{width}x{height}'
    (evidence / f'{stem}.json').write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding='utf-8')
    page.screenshot(path=evidence / f'{stem}.png')
