// ============================================================
// Markdown 渲染工具测试
// ============================================================
import { describe, it, expect } from 'vitest';
import { renderMarkdown, extractCitationIndices, findCitationByIndex } from '../../src/utils/markdown';

describe('renderMarkdown', () => {
  // 1. 粗体
  it('应正确渲染粗体 **text**', () => {
    const result = renderMarkdown('这是**粗体**文本');
    expect(result).toContain('<strong>粗体</strong>');
  });

  // 2. 斜体
  it('应正确渲染斜体 *text*', () => {
    const result = renderMarkdown('这是*斜体*文本');
    expect(result).toContain('<em>斜体</em>');
  });

  // 3. 代码块
  it('应正确渲染代码块 ```code```', () => {
    const result = renderMarkdown('```js\nconsole.log("hello");\n```');
    expect(result).toContain('<pre>');
    expect(result).toContain('<code');
    // 注意：HTML 转义会将双引号转为 &quot;
    expect(result).toContain('console.log(');
  });

  // 4. 行内代码
  it('应正确渲染行内代码 `code`', () => {
    const result = renderMarkdown('使用`const x = 1`定义变量');
    expect(result).toContain('<code>const x = 1</code>');
  });

  // 5. 表格
  it('应正确渲染 Markdown 表格', () => {
    const result = renderMarkdown('| 列A | 列B |\n| --- | --- |\n| 值1 | 值2 |');
    expect(result).toContain('<table>');
    expect(result).toContain('<th>列A</th>');
    expect(result).toContain('<td>值1</td>');
    expect(result).toContain('<td>值2</td>');
  });

  // 6. 引用标记 [^N]
  it('应将引用标记 [^N] 转换为可点击上标', () => {
    const result = renderMarkdown('毛利率下降了2.4个百分点[^1]');
    expect(result).toContain('<sup class="citation-ref" data-citation-index="1">');
    expect(result).toContain('[1]</sup>');
  });

  // 7. 多个引用标记
  it('应支持多个引用标记', () => {
    const result = renderMarkdown('原因包括成本上升[^1]和价格竞争[^2]');
    expect(result).toContain('data-citation-index="1"');
    expect(result).toContain('data-citation-index="2"');
  });

  // 8. 空字符串
  it('应正确处理空字符串', () => {
    const result = renderMarkdown('');
    expect(result).toBe('');
  });

  // 9. 特殊字符
  it('应转义 HTML 特殊字符防止 XSS', () => {
    const result = renderMarkdown('<script>alert("xss")</script>');
    expect(result).not.toContain('<script>');
    expect(result).toContain('&lt;script&gt;');
  });

  // 10. 嵌套格式
  it('应支持粗体和斜体的组合', () => {
    // 注意：**和*的嵌套需要小心处理
    const result = renderMarkdown('包含**粗体**和*斜体*的文本');
    expect(result).toContain('<strong>粗体</strong>');
    expect(result).toContain('<em>斜体</em>');
  });

  // 11. 无序列表
  it('应正确渲染无序列表', () => {
    const result = renderMarkdown('- 项目A\n- 项目B\n- 项目C');
    expect(result).toContain('<ul>');
    expect(result).toContain('<li>项目A</li>');
  });

  // 12. 混合内容
  it('应正确处理包含多种格式的混合内容', () => {
    const result = renderMarkdown(
      '**毛利率分析**\n\n毛利率从*35.2%*下降至*32.8%*[^1]。\n\n```\n下降幅度: 2.4个百分点\n```'
    );
    expect(result).toContain('<strong>毛利率分析</strong>');
    expect(result).toContain('<em>35.2%</em>');
    expect(result).toContain('data-citation-index="1"');
    expect(result).toContain('<pre><code>');
  });
});

describe('extractCitationIndices', () => {
  it('应提取所有引用索引', () => {
    const html = '<sup data-citation-index="1">[1]</sup> 和 <sup data-citation-index="3">[3]</sup>';
    const indices = extractCitationIndices(html);
    expect(indices).toEqual([1, 3]);
  });

  it('无引用时应返回空数组', () => {
    const html = '<p>普通文本</p>';
    const indices = extractCitationIndices(html);
    expect(indices).toEqual([]);
  });

  it('应去重并排序', () => {
    const html =
      '<sup data-citation-index="3">[3]</sup><sup data-citation-index="1">[1]</sup><sup data-citation-index="1">[1]</sup>';
    const indices = extractCitationIndices(html);
    expect(indices).toEqual([1, 3]);
  });
});

describe('findCitationByIndex', () => {
  const citations = [
    { index: 1, doc_id: 'doc_a', doc_title: '报告A', page_num: 23, snippet: '片段1' },
    { index: 2, doc_id: 'doc_b', doc_title: '报告B', page_num: 45, snippet: '片段2' },
  ];

  it('应根据索引找到对应引用', () => {
    const citation = findCitationByIndex(citations, 1);
    expect(citation).toBeDefined();
    expect(citation!.doc_id).toBe('doc_a');
    expect(citation!.page_num).toBe(23);
  });

  it('找不到时应返回 undefined', () => {
    const citation = findCitationByIndex(citations, 99);
    expect(citation).toBeUndefined();
  });
});
