// What is that lamp?
await scene('Slow Rooms', 1210, 700);
await sleep(500);
await go(1010, 520, 900);
await keys('Super Shift C', 'Super_L', 'Shift_L', 'c');
await overlay();
await sleep(520);
await circle(826, 634, 92, 82, 950);
await browser();
await sleep(500);
await go(1190, 760, 800);
await sleep(3600);
speed(4);
await scroll(18, 1100);
speed(1);
await sleep(3500);
note('end');
