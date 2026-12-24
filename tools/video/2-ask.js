// How do I look after that plant?
await scene('Slow Rooms', 1100, 380);
await sleep(300);
await keys('Super Shift C', 'Super_L', 'Shift_L', 'c');
await overlay();
await sleep(420);
await circle(556, 748, 158, 166, 1000, 1.08, -1.2);
await sleep(520);
await type('How often should I water this?');
await sleep(350);
await keys('Enter', 'Return');
await browser();
await sleep(500);
await go(1190, 740, 800);
await sleep(4200);
await scroll(18, 1100);
await sleep(3800);
note('end');
