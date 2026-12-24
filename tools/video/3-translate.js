// What does the menu say?
await scene('menu.jpg', 1330, 640);
await sleep(400);
await keys('Super Shift C', 'Super_L', 'Shift_L', 'c');
const o = await overlay();
await sleep(700);
await go(817, 494, 650);
await sleep(120);
press();
await during(1050, t => {
    const e = smooth(t);
    put(817 + 306 * e + 40 * Math.sin(Math.PI * e), 494 + 274 * e);
});
release();
await sleep(520);
const button = await until(() => o._bar.get_children().find(b => b.label === 'Translate'));
const [bx, by] = button.get_transformed_position(), [bw, bh] = button.get_transformed_size();
await go(bx + bw * 0.6, by + bh * 0.55, 560);
await sleep(140);
await tap();
await browser();
await sleep(400);
await go(1180, 800, 800);
await sleep(5200);
note('end');
