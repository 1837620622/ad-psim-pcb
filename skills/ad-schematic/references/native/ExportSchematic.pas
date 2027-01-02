Procedure ExportSchematic;
Var
    Inputs, Status : TStringList;
    SourcePath, TargetPath, Entry : String;
    I, Sep : Integer;
    ServerDoc : IServerDocument;
    Doc : ISch_Document;
    Picture : TMetafile;
    Canvas : TMetafileCanvas;
Begin
    Inputs := TStringList.Create;
    Status := TStringList.Create;
    Try
        Try
            Inputs.LoadFromFile('__INPUTS__');
            For I := 0 To Inputs.Count - 1 Do
            Begin
                Entry := Inputs.Strings(I);
                Sep := Pos('|', Entry);
                If Sep = 0 Then Continue;
                SourcePath := Copy(Entry, 1, Sep-1);
                TargetPath := Copy(Entry, Sep+1, Length(Entry));
                ServerDoc := Client.OpenDocument('SCH', SourcePath);
                If ServerDoc = Nil Then
                Begin
                    Status.Add('Failed=OpenDocument ' + SourcePath);
                    Status.SaveToFile('__STATUS__');
                    Exit;
                End;
                Try
                    Client.ShowDocument(ServerDoc);
                    Doc := SchServer.GetSchDocumentByPath(SourcePath);
                    If Doc = Nil Then
                    Begin
                        Status.Add('Failed=GetSchDocumentByPath ' + SourcePath);
                        Status.SaveToFile('__STATUS__');
                        Exit;
                    End;
                    Picture := TMetafile.Create;
                    Try
                        Picture.Enhanced := True;
                        Picture.Width := 6000;
                        Picture.Height := 4000;
                        Canvas := TMetafileCanvas.Create(Picture, 0);
                        Try
                            Doc.RedrawToDC(Canvas.Handle, 0, 1);
                        Finally
                            Canvas.Free;
                        End;
                        Picture.SaveToFile(TargetPath);
                    Finally
                        Picture.Free;
                    End;
                    Status.Add('Exported=' + IntToStr(I));
                    Status.SaveToFile('__STATUS__');
                Finally
                    Client.CloseDocument(ServerDoc);
                End;
            End;
            Status.Add('Complete');
            Status.SaveToFile('__STATUS__');
        Except
            Status.Add('Failed=Unhandled DelphiScript exception in ExportSchematic');
            Status.SaveToFile('__STATUS__');
        End;
    Finally
        Status.Free;
        Inputs.Free;
    End;
End;
