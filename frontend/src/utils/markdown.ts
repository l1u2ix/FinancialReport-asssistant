// ============================================================
// Markdown 渲染工具
// 支持：粗体、斜体、代码块、行内代码、表格、引用标记 [^N]
// 注意：不使用第三方库 marked（未包含在 package.json 中），
//       使用轻量级自实现解析器
// ============================================================

/**
 * 渲染 Markdown 文本为 HTML
 * 支持的语法：
 * - **粗体**
 * - *斜体*
 * - ```代码块```
 * - `行内代码`
 * - 表格（| --- |）
 * - [^N] 引用标记
 * - 有序/无序列表
 * - 换行
 */
export function renderMarkdown(content: string): string {
  if (!content) return '';

  let html = escapeHtml(content);

  // 1. 代码块（```语言\n代码\n```）— 必须在其他处理之前
  html = html.replace(/```(\w*)\n([\s\S]*?)```/g, (_match, lang, code) => {
    const langAttr = lang ? ` class="language-${escapeHtml(lang)}"` : '';
    return `<pre><code${langAttr}>${code.trim()}</code></pre>`;
  });

  // 2. 行内代码（`代码`）
  html = html.replace(/`([^`]+)`/g, '<code>$1</code>');

  // 3. 粗体（**text**）
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');

  // 4. 斜体（*text*）— 注意不要与 ** 冲突
  html = html.replace(/(?<!\*)\*([^*\n]+)\*(?!\*)/g, '<em>$1</em>');

  // 5. 表格转换
  html = renderTable(html);

  // 6. 无序列表（- item 或 * item）
  html = html.replace(/^[\-\*] (.+)$/gm, '<li>$1</li>');
  html = html.replace(/((?:<li>.*<\/li>\n?)+)/g, '<ul>$1</ul>');

  // 7. 有序列表（1. item）
  html = html.replace(/^\d+\. (.+)$/gm, '<li>$1</li>');

  // 8. 引用标记 [^N] — 转换为可点击上标
  html = html.replace(/\[\^(\d+)\]/g, (_match, index) => {
    return `<sup class="citation-ref" data-citation-index="${index}">[${index}]</sup>`;
  });

  // 9. 段落处理 — 将双换行分割的文本包装为 <p>
  html = html
    .split(/\n\n+/)
    .map(block => {
      const trimmed = block.trim();
      if (!trimmed) return '';
      // 已经是块级元素（pre/ul/table）则不包裹
      if (/^<(pre|ul|ol|table|h[1-6]|blockquote)/.test(trimmed)) {
        return trimmed;
      }
      // 单换行转为 <br>
      const withBreaks = trimmed.replace(/\n/g, '<br>');
      return `<p>${withBreaks}</p>`;
    })
    .join('\n');

  return html;
}

/**
 * 渲染 Markdown 表格
 * 输入示例：
 * | 列1 | 列2 |
 * | --- | --- |
 * | 值1 | 值2 |
 */
function renderTable(html: string): string {
  // 匹配表格行
  const lines = html.split('\n');
  const result: string[] = [];
  let inTable = false;
  let tableRows: string[][] = [];
  let headerRow: string[] | null = null;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    const isTableLine = /^\|.+\|$/.test(line);
    const isSeparatorLine = /^\|[\s\-:]+\|$/.test(line);

    if (isTableLine && !isSeparatorLine) {
      if (!inTable) {
        inTable = true;
        headerRow = null;
        tableRows = [];
      }
      const cells = line
        .replace(/^\||\|$/g, '')
        .split('|')
        .map(c => c.trim());

      if (!headerRow) {
        headerRow = cells;
      } else {
        tableRows.push(cells);
      }
    } else if (isSeparatorLine && inTable) {
      // 分隔行，跳过
      continue;
    } else {
      // 表格结束
      if (inTable && headerRow) {
        result.push(buildTableHtml(headerRow, tableRows));
        inTable = false;
        headerRow = null;
        tableRows = [];
      }
      result.push(line);
    }
  }

  // 文件末尾的表格
  if (inTable && headerRow) {
    result.push(buildTableHtml(headerRow, tableRows));
  }

  return result.join('\n');
}

function buildTableHtml(headers: string[], rows: string[][]): string {
  const headerHtml = '<tr>' + headers.map(h => `<th>${h}</th>`).join('') + '</tr>';
  const bodyHtml = rows
    .map(row => '<tr>' + row.map(c => `<td>${c}</td>`).join('') + '</tr>')
    .join('');
  return `<table><thead>${headerHtml}</thead><tbody>${bodyHtml}</tbody></table>`;
}

/**
 * HTML 转义，防止 XSS
 */
function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

/**
 * 从 HTML 中提取引用索引列表
 * 用于在组件中绑定引用点击事件
 */
export function extractCitationIndices(html: string): number[] {
  const regex = /data-citation-index="(\d+)"/g;
  const indices: number[] = [];
  let match: RegExpExecArray | null;
  while ((match = regex.exec(html)) !== null) {
    indices.push(parseInt(match[1], 10));
  }
  return [...new Set(indices)].sort((a, b) => a - b);
}

/**
 * 在消息内容中查找指定索引的引用
 */
export function findCitationByIndex(
  citations: import('../types').Citation[],
  index: number
): import('../types').Citation | undefined {
  return citations.find(c => c.index === index);
}
