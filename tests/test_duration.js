console.assert(formatDuration(0) === '00:00', 'Ошибка 0 секунд');

console.assert(formatDuration(5) === '00:05', 'Ошибка 5 секунд');

console.assert(formatDuration(16) === '00:16', 'Ошибка 16 секунд');

console.assert(formatDuration(60) === '01:00', 'Ошибка 60 секунд');

console.assert(formatDuration(125) === '02:05', 'Ошибка 125 секунд');

console.assert(
  formatDuration(3661) === '01:01:01',
  'Ошибка длительности больше часа'
);

console.assert(
  formatDuration(NaN) === 'Длительность недоступна',
  'Ошибка обработки NaN'
);

console.assert(
  formatDuration(Infinity) === 'Длительность недоступна',
  'Ошибка обработки Infinity'
);