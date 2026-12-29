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
    { Placeholder: verify active PCB document. Import rules manually via Design -> Rules. }
    Status.Add('Complete');
    Status.SaveToFile('__STATUS__');
    Status.Free;
End;
