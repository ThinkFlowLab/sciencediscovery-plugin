export const TEXT={evolve:{
 detail:{
   treeAria:n=>"搜索树，共 "+n+" 个候选",treeEmpty:"还没有候选",nodeTitle:i=>"候选 "+(i+1),generation:i=>"第 "+i+" 代",bestTag:"最优",nodeList:"候选流水",
   children:"子节点",closeInspector:"关闭候选详情",closeSource:"关闭源码",expandSource:"放大源码",root:"基线程序",score:"复评得分",source:"源码变更"
 },
 chart:{aria:()=>"得分演进",empty:"还没有得分",baseline:"基线",best:"当前最优",test:"留出验证",significant:"训练得分",failed:"评估失败",xAxis:"候选序号",belowBaseline:"低于基线"},
 inspector:{
   cancelled:"已取消",notEvaluatedShort:"未评估",parent:"父节点",hidden:n=>"已折叠 "+n+" 行相同代码",loading:"正在读取源码",
   noParent:"起始版本",unavailable:"未找到完整的候选或父节点源码",unchanged:"与父节点源码相同",raw:"原始信息",
   evaluatedFailure:"评估失败",cancelledDetail:"已停止评估",violated:"未满足约束"
 }
}}
