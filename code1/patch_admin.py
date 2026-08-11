
import re

file_path = 'admin.html'

with open(file_path, 'r', encoding='utf-8') as f:
    content = f.read()

# 1. 在表格头部插入 "操作" 列
content = content.replace(
    '<th class="px-4 py-2 border-b font-medium text-right">应结金额</th>',
    '<th class="px-4 py-2 border-b font-medium text-right">应结金额</th><th class="px-4 py-2 border-b font-medium text-center">操作</th>'
)

# 2. 在表格行中插入 "确认支付" 按钮
# 匹配应结金额的 td 标签，并在其后插入操作 td
pattern = r'(<td class="px-4 py-3 font-mono text-xs text-right font-bold text-indigo-600">￥\$\{row\.commission\.toFixed\(2\)\}</td>)'
replacement = r'\1<td class="px-4 py-3 text-center"><button onclick="confirmPayment(${data.staff_id}, ${row.commission}, \`${startDate}\`, \`${endDate}\`)" class="bg-emerald-500 text-white px-2 py-1 rounded text-[10px] font-bold hover:bg-emerald-600 transition-colors">确认支付</button></td>'
content = re.sub(pattern, replacement, content)

# 3. 修复 colspan
content = content.replace('colspan="6"', 'colspan="7"')

# 4. 插入 confirmPayment 函数定义
# 寻找 exportSettlementExcel 函数的定义位置
insert_pos = content.find('function exportSettlementExcel() {')
confirm_payment_func = """
        async function confirmPayment(staffId, amount, startDate, endDate) {
            if (!confirm(`确定要确认支付该笔佣金 ￥${amount.toFixed(2)} 吗？`)) return;
            try {
                const res = await fetch('/api/admin/staff/settle_confirm', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        staff_id: staffId,
                        amount: amount,
                        start_date: startDate,
                        end_date: endDate
                    })
                });
                const result = await res.json();
                if (res.ok) {
                    alert(result.message);
                    loadStaff(); // 刷新余额
                } else {
                    alert(result.message || '确认支付失败');
                }
            } catch (e) {
                alert('网络错误: ' + e);
            }
        }

"""
content = content[:insert_pos] + confirm_payment_func + content[insert_pos:]

with open(file_path, 'w', encoding='utf-8') as f:
    f.write(content)

print("Patch applied successfully!")
