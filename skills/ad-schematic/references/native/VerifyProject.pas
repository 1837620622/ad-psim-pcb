Procedure VerifyProject;
Var
    Workspace : IWorkspace;
    Project : IProject;
    Violation : IViolation;
    Messages : IMessagesManager;
    Item : IMessageItem;
    Inputs, Lines, NetLines : TStringList;
    Requested, LevelText : String;
    I, J, K, L : Integer;
    Ok : Boolean;
    ServerDoc : IServerDocument;
    NativeDoc, FlatDoc : IDocument;
    Net : INet;
    NetPin : INetItem;
    Cancelled : LongBool;
    Found : Boolean;
Begin
    Inputs := TStringList.Create;
    Try
        Try
            Inputs.LoadFromFile('__INPUTS__');
            Requested := Inputs.Strings(0);
            Workspace := GetWorkspace;
            If Workspace = Nil Then
            Begin
                Lines := TStringList.Create;
                Lines.Add('Failed=GetWorkspace returned Nil');
                Lines.SaveToFile('__STATUS__');
                Lines.Free;
                Exit;
            End;
            Workspace.DM_OpenProject(Requested, True);
            Found := False;
            For I := 0 To Workspace.DM_ProjectCount - 1 Do
            Begin
                Project := Workspace.DM_Projects(I);
                If Project = Nil Then Continue;
                If UpperCase(Project.DM_ProjectFullPath) = UpperCase(Requested) Then
                Begin
                    Found := True;
                    Lines := TStringList.Create;
                    NetLines := TStringList.Create;
                    Try
                        Lines.Add('Project=' + Project.DM_ProjectFullPath);
                        For J := 1 To Inputs.Count - 1 Do
                        Begin
                            ServerDoc := Client.OpenDocument('SCH', Inputs.Strings(J));
                            If ServerDoc <> Nil Then Client.ShowDocument(ServerDoc);
                        End;
                        Project.DM_SetAsCurrentProject;
                        Cancelled := False;
                        Ok := Project.DM_CompileEx(True, Cancelled);
                        Lines.Add('LogicalDocumentCount=' + IntToStr(Project.DM_LogicalDocumentCount));
                        For J := 0 To Project.DM_LogicalDocumentCount - 1 Do
                        Begin
                            NativeDoc := Project.DM_LogicalDocuments(J);
                            If NativeDoc = Nil Then Continue;
                            If UpperCase(NativeDoc.DM_DocumentKind) <> 'SCH' Then Continue;
                            Lines.Add('Document=' + NativeDoc.DM_FullPath);
                            Lines.Add('ComponentCount=' + IntToStr(NativeDoc.DM_ComponentCount));
                            Lines.Add('NetCount=' + IntToStr(NativeDoc.DM_NetCount));
                        End;
                        FlatDoc := Project.DM_DocumentFlattened;
                        If (FlatDoc <> Nil) And (FlatDoc.DM_NetCount > 0) Then
                        Begin
                            Lines.Add('FlattenedNetCount=' + IntToStr(FlatDoc.DM_NetCount));
                            For K := 0 To FlatDoc.DM_NetCount - 1 Do
                            Begin
                                Net := FlatDoc.DM_Nets(K);
                                If Net = Nil Then Continue;
                                For L := 0 To Net.DM_PinCount - 1 Do
                                Begin
                                    NetPin := Net.DM_Pins(L);
                                    If NetPin = Nil Then Continue;
                                    NetLines.Add(Net.DM_NetName + '|' + NetPin.DM_PhysicalPartDesignator + '|' + NetPin.DM_PinNumber);
                                End;
                            End;
                        End
                        Else
                        Begin
                            Lines.Add('FlattenedNetCount=0');
                            For J := 0 To Project.DM_LogicalDocumentCount - 1 Do
                            Begin
                                NativeDoc := Project.DM_LogicalDocuments(J);
                                If NativeDoc = Nil Then Continue;
                                If UpperCase(NativeDoc.DM_DocumentKind) <> 'SCH' Then Continue;
                                For K := 0 To NativeDoc.DM_NetCount - 1 Do
                                Begin
                                    Net := NativeDoc.DM_Nets(K);
                                    If Net = Nil Then Continue;
                                    For L := 0 To Net.DM_PinCount - 1 Do
                                    Begin
                                        NetPin := Net.DM_Pins(L);
                                        If NetPin = Nil Then Continue;
                                        NetLines.Add(Net.DM_NetName + '|' + NetPin.DM_PhysicalPartDesignator + '|' + NetPin.DM_PinNumber);
                                    End;
                                End;
                            End;
                        End;
                        NetLines.SaveToFile('__NETS__');
                        For J := 0 To Project.DM_ViolationCount - 1 Do
                        Begin
                            Violation := Project.DM_Violations(J);
                            If Violation = Nil Then Continue;
                            LevelText := '[Other]';
                            If Violation.DM_ErrorLevel = eErrorLevelWarning Then LevelText := '[Warning]';
                            If Violation.DM_ErrorLevel = eErrorLevelError Then LevelText := '[Error]';
                            If Violation.DM_ErrorLevel = eErrorLevelFatal Then LevelText := '[Fatal]';
                            Lines.Add(LevelText + ' ' + Violation.DM_DescriptorString + ' ' + Violation.DM_DetailString);
                        End;
                        If Ok Then Lines.Add('DM_Compile_return=True')
                        Else Lines.Add('DM_Compile_return=False');
                        If Cancelled Then Lines.Add('Cancelled=True') Else Lines.Add('Cancelled=False');
                        NetLines.Clear;
                        Messages := Workspace.DM_MessagesManager;
                        If Messages <> Nil Then
                        Begin
                            For J := 0 To Messages.MessagesCount - 1 Do
                            Begin
                                Item := Messages.Messages(J);
                                If Item = Nil Then Continue;
                                NetLines.Add('[' + Item.MsgClass + '] ' + Item.Text);
                            End;
                        End;
                        NetLines.SaveToFile('__MESSAGES__');
                        Lines.Add('Complete');
                        Lines.SaveToFile('__STATUS__');
                    Finally
                        NetLines.Free;
                        Lines.Free;
                    End;
                    Break;
                End;
            End;
            If Not Found Then
            Begin
                Lines := TStringList.Create;
                Lines.Add('Failed=Project not found in workspace: ' + Requested);
                Lines.SaveToFile('__STATUS__');
                Lines.Free;
            End;
        Except
            Lines := TStringList.Create;
            Lines.Add('Failed=Unhandled DelphiScript exception in VerifyProject');
            Lines.SaveToFile('__STATUS__');
            Lines.Free;
        End;
    Finally
        Inputs.Free;
    End;
End;
