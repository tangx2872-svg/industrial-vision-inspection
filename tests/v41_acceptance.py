# -*- coding: utf-8 -*-
"""V4.1 验收测试：空库单图 + 批量推理，核对 10 张 20 个分数，截图实验页与复核页。"""
from playwright.sync_api import sync_playwright
from PIL import Image
import urllib.request as u, json, csv, time, os

URL = os.getenv('INSPECTION_URL', 'http://127.0.0.1:8797')
OUT = os.path.dirname(os.path.abspath(__file__))

def get(path):
    return json.load(u.urlopen(URL + '/api/' + path))

def main():
    with sync_playwright() as s:
        b = s.chromium.launch(channel='chrome')
        t = b.new_page(viewport={'width': 1366, 'height': 768})
        t.set_default_timeout(90000)
        errors = []
        t.on('pageerror', lambda e: errors.append(str(e)))

        def shot(name):
            t.wait_for_timeout(500)
            p = os.path.join(OUT, name + '.png')
            t.screenshot(path=p)
            im = Image.open(p); im.thumbnail((700, 400)); im.save(os.path.join(OUT, name + '_s.png'))

        # 1. 首页
        t.goto(URL)
        shot('v41_home')

        # 2. 单图推理（hole_1_007）
        t.click('#qa-single-btn')
        t.wait_for_selector('#review-viewer')
        t.wait_for_function("document.querySelector('#viewer-overlay-img').naturalWidth>0")
        t.wait_for_timeout(600)
        print('[单图] ICLRA =', t.inner_text('#meta-iclra'))
        shot('v41_single')

        # 3. 返回首页，批量 10 张
        t.goto(URL, wait_until='networkidle')
        t.click('#qa-batch-btn')
        t.wait_for_selector('#review-viewer')
        t.wait_for_function("document.querySelector('#viewer-overlay-img').naturalWidth>0")
        t.wait_for_timeout(800)
        print('[批量] 首张 ICLRA =', t.inner_text('#meta-iclra'))
        shot('v41_batch')

        # 4. 实验页：测试集评估
        t.click('[data-page=experiment]')
        t.click('[data-tab=test]')
        t.wait_for_timeout(800)
        shot('v41_exp_test')
        print('[实验·测试集]', t.inner_text('#exp-test-body')[:600].replace('\n', ' | '))

        # 5. 实验页：验证集选优
        t.click('[data-tab=selection]')
        t.wait_for_timeout(800)
        shot('v41_exp_selection')

        # 6. 实验页：消融与外部验证（含归档宏平均）
        t.click('[data-tab=ablation]')
        t.wait_for_timeout(800)
        shot('v41_exp_ablation')
        print('[实验·消融宏平均]', t.inner_text('#exp-archive-macro')[:300])

        # 7. 复核页截图（已完成状态）
        t.click('[data-page=review]')
        t.wait_for_timeout(600)
        shot('v41_review')

        print('[页面错误]', errors if errors else '无')

    # 8. 核对 10 张 20 个分数
    scores = {r['file'].split('/')[-1]: r for r in csv.DictReader(open(
        os.path.join(OUT, '..', 'model', 'demo', 'scores.csv'),
        encoding='utf-8-sig'))}
    batches = get('batches')['batches']
    # 找批量批次（is_sample）
    bid = None
    for b in batches:
        d = get('batches/' + b['id'])
        if d.get('is_sample'):
            bid = b['id']; break
    if not bid:
        print('[核对] 未找到批量批次'); return
    items = get('batches/' + bid)['items']
    print('[核对] 批量批次 item 数 =', len(items))
    max_err = 0.0
    for it in items:
        fn = it['filename']
        if fn not in scores:
            print('  跳过未知样本:', fn); continue
        for m in ['ICLRA', 'F0']:
            exp = float(scores[fn][m])
            got = it[m.lower() + '_score']
            err = abs(got - exp)
            max_err = max(max_err, err)
    print('[核对] 10 张 20 分数最大误差 =', max_err, '（应为 0）')
    print('[核对] 通过' if max_err == 0 else '[核对] 存在误差！')

if __name__ == '__main__':
    main()
