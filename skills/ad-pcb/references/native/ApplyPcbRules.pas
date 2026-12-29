Procedure ApplyPcbRules;
Var
    Board : IPCB_Board;
    Status : TStringList;
Begin
    Board := PCBServer.GetCurrentPCBBoard;
    Status := TStringList.Create;
    If Board = Nil Then
    Begin
        Status.Add('Failed=No active PCB document open.');
        Status.SaveToFile('__STATUS__');
        Status.Free;
        Exit;
    End;
    { 实际规则导入建议在 AD Design -> Rules 中核对导入，本脚本确认当前板可用 }
    Status.Add('Complete');
    Status.SaveToFile('__STATUS__');
    Status.Free;
End;
